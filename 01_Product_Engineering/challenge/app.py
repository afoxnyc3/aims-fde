"""The server.

`gradio.Server` is a FastAPI app with Gradio's API engine bolted in. You get
queueing, streaming, and MCP for free, but you bring your own frontend. That
split is the point: the API is the product, the UI is disposable.
"""

import json
import os
import sqlite3
from pathlib import Path

from fastapi.responses import HTMLResponse
from gradio import Error, Server
from pydantic import ValidationError

import memory
from corpus import CorpusMissing
from llm import ReplyError, stream_reply
from qa import AnswerUnavailable, answer_question, source_page
from qa_schema import QuestionRequest
from schema import Request, solve

app = Server()

FRONTEND = Path(__file__).parent / "frontend" / "index.html"


# --- The API -----------------------------------------------------------------


def _validation_details(exc: ValidationError) -> str:
    """Field paths and messages only: the rejected input is never echoed back."""
    problems = []
    for error in exc.errors(include_input=False):
        field = ".".join(str(part) for part in error["loc"])
        # Whole-input errors (not JSON, not an object) have no field to name.
        problems.append(f"{field}: {error['msg']}" if field else error["msg"])
    return "; ".join(problems)


CORPUS_MISSING = "The retrieval corpus is not mounted; set CORPUS_PATH."

# The `-> str` return annotation is REQUIRED. Without it Gradio infers zero
# output components and silently returns nothing. Ask us how we know.


# General chat spends the model key for whoever can reach the port, so the caller's
# input is bounded before it is sent: no caller-supplied system turns, and a cap on
# every size the caller controls. Override the caps with environment variables.
CHAT_MAX_MESSAGE_CHARS = int(os.getenv("CHAT_MAX_MESSAGE_CHARS", "8000"))
CHAT_MAX_HISTORY_TURNS = int(os.getenv("CHAT_MAX_HISTORY_TURNS", "40"))
CHAT_MAX_REPLY_TOKENS = int(os.getenv("CHAT_MAX_REPLY_TOKENS", "1024"))
CHAT_TIMEOUT_S = float(os.getenv("CHAT_TIMEOUT_S", "120"))
CHAT_ROLES = {"user", "assistant"}


def _checked_history(history: list | None) -> list[dict]:
    """Only user/assistant text turns, within the caps. The input is never echoed back."""
    history = history or []
    if len(history) > CHAT_MAX_HISTORY_TURNS:
        raise Error(f"Chat history is too long: at most {CHAT_MAX_HISTORY_TURNS} turns. Start a new chat.")
    turns = []
    for turn in history:
        if not (isinstance(turn, dict) and turn.get("role") in CHAT_ROLES and isinstance(turn.get("content"), str)):
            raise Error("Invalid chat history: each turn needs a role of user or assistant and text content.")
        if len(turn["content"]) > CHAT_MAX_MESSAGE_CHARS:
            raise Error(f"Invalid chat history: a turn is longer than {CHAT_MAX_MESSAGE_CHARS} characters.")
        turns.append({"role": turn["role"], "content": turn["content"]})
    return turns


@app.api(name="chat")
def chat(message: str, history: list | None = None) -> str:
    """Stream a reply to one user message."""
    if not isinstance(message, str) or not message.strip():
        raise Error("Send a message.")
    if len(message) > CHAT_MAX_MESSAGE_CHARS:
        raise Error(f"Message is too long: at most {CHAT_MAX_MESSAGE_CHARS} characters.")
    turns = _checked_history(history)
    try:
        yield from stream_reply(message, turns, max_tokens=CHAT_MAX_REPLY_TOKENS, timeout=CHAT_TIMEOUT_S)
    except ReplyError as exc:
        raise Error(str(exc)) from None


@app.api(name="recommend_onboarding_access")
def recommend_onboarding_access(onboarding_ticket_json: str) -> str:
    """Recommend standard access for one masked synthetic onboarding ticket.

    Send Request JSON with ticket_ref, ticket_text, and comments. Comments carry
    trusted JSM author IDs/types and timestamps; optional redacted_sections and
    unavailable_sections mark gaps, and optional issue_type is the trusted JSM type. Return Response JSON: a recommendation,
    clarification/review, ignored ticket, or processing failure. No account or
    ticket writes. Invalid input is a validation error, not a failed Response.
    """
    try:
        request = Request.model_validate_json(onboarding_ticket_json)
    except ValidationError as exc:
        raise Error(f"Invalid onboarding request: {_validation_details(exc)}") from None
    try:
        store = memory.default()
    except sqlite3.Error:
        # An unusable memory file must not stop a recommendation; the ticket is worked without it.
        memory.LOG.warning("memory database could not be opened; working without it")
        store = None
    if store is None:
        return solve(request).model_dump_json()
    return memory.solve_remembered(request, solve, store, memory.default_scope()).model_dump_json()


@app.api(name="explain_onboarding_decision")
def explain_onboarding_decision(ticket_ref: str) -> str:
    """Say what this service did on one onboarding ticket, from its own log.

    Send the ticket reference used in the recommendation request. Returns JSON
    {"ticket_ref", "runs"}: one entry per run, oldest first, with the status,
    review reason, approver role and standard version the service returned, and
    whether the run called the pipeline (`pipeline_ran`) or returned an earlier
    answer for an unchanged ticket (`replay_of` names that run). An unknown
    ticket has no runs. The entries are the service's records of its own
    Responses, not a model's account. Read-only. No names or ticket text.

    Off unless MEMORY_EXPLAIN=1. Nothing here asks who is calling, so anyone who
    can reach the port and knows a ticket key can read that ticket's history.
    Turn it on only where the port is reachable by the service desk alone, until
    sign-in and a per-ticket access check exist (Week 9).
    """
    if os.getenv("MEMORY_EXPLAIN") != "1":
        raise Error("Ticket history is not enabled on this service.")
    if not isinstance(ticket_ref, str) or not ticket_ref.strip():
        raise Error("Send a ticket reference.")
    try:
        store = memory.default()
        if store is None:
            raise Error("Memory is not configured; set MEMORY_PATH.")
        # The reference is matched exactly as the recommendation request sent it.
        return json.dumps(memory.explain(store, memory.default_scope(), ticket_ref))
    except sqlite3.Error:
        raise Error("The memory database is unavailable. Try again later.") from None


@app.api(name="answer_onboarding_question")
def answer_onboarding_question(question_json: str) -> str:
    """Answer a question about onboarding tickets or the draft access standard, citing records.

    Send JSON {"question": "..."}: one plain-language question, up to 2000
    characters. For example: which clubs give a Lifeguard a staff login; what
    standard role a ticket's job title maps to; what happened on a named new
    hire's ticket; how a kind of ticket is routed.

    Returns QuestionAnswer JSON. When answered, `answer` names its records in
    square brackets and `sources` lists them: SYN-* pages are synthetic
    onboarding tickets, STD-* pages are the draft v0.1 standard (unratified).
    If a named ticket lacks the fact asked for, the answer says so and cites the
    ticket; `declined` is false, so read the answer, not the flag, to learn
    whether the fact was found. When no record covers the question, including
    a policy the standard does not address, `declined` is true, `answer` is
    null and `decline_reason` says why; do not answer from elsewhere. `trace`
    lists every retrieval call by tool name and size, never its arguments. Read-only: no tickets or accounts are changed,
    and it never returns credentials. Invalid JSON is a validation error.
    """
    try:
        request = QuestionRequest.model_validate_json(question_json)
    except ValidationError as exc:
        raise Error("Invalid question: " + _validation_details(exc)) from None
    try:
        return answer_question(request).model_dump_json()
    except CorpusMissing:
        raise Error(CORPUS_MISSING) from None
    except AnswerUnavailable as exc:
        raise Error(f"No answer: {exc}. Try again later.") from None


@app.api(name="read_source_record")
def read_source_record(page_name: str) -> str:
    """Return the full text of one record by name, so a reader can check a cited source.

    Send a page name as it appears in an answer's `sources`: SYN-* is a
    synthetic onboarding ticket, STD-* a page of the draft v0.1 standard
    (unratified). Returns JSON {"name", "title", "text"}. Read-only. An unknown
    name is an error, not an empty record. Any page can be read, not only cited
    ones: fine for the synthetic corpus, and a per-user access check to add
    before a real one is mounted (Week 9).
    """
    try:
        page = source_page(page_name)
    except CorpusMissing:
        raise Error(CORPUS_MISSING) from None
    if page is None:
        # The name is not echoed back, the same rule as the validation errors above.
        raise Error("Unknown record: send a name from an answer's sources, such as STD-role-list.")
    return json.dumps({"name": page.name, "title": page.title, "text": page.text})


# --- The frontend ------------------------------------------------------------
# Defining a route at "/" replaces Gradio's default UI with ours.


@app.get("/", response_class=HTMLResponse)
def homepage() -> str:
    return FRONTEND.read_text(encoding="utf-8")


@app.get("/health")
def health() -> dict:
    """Your future ops team will thank you. Load balancers need this."""
    return {"status": "ok", "model": os.getenv("LLM_MODEL", "gpt-4.1-mini")}


if __name__ == "__main__":
    # Loopback by default: nothing here asks who is calling, and every endpoint
    # spends the model key. The container sets GRADIO_SERVER_NAME=0.0.0.0 (see the
    # Dockerfile) because a container's loopback is not reachable from the host;
    # there, `docker run -p 127.0.0.1:7860:7860` is what keeps it on this machine.
    # "Reachable from where, exactly?" is still the question to go ask before
    # widening either one.
    host = os.getenv("GRADIO_SERVER_NAME", "127.0.0.1")

    # Read the port rather than hardcoding it, so a machine that already has
    # something on 7860 can move this one without editing code.
    port = int(os.getenv("GRADIO_SERVER_PORT", "7860"))

    # When bound to 0.0.0.0 Gradio announces that address, which is not one a
    # browser can open. Windows rejects it outright; macOS and Linux quietly
    # redirect it to localhost, which is why it looks fine on some machines and
    # broken on others. Print the one that always works.
    print(f"\n  Open http://localhost:{port} in your browser\n", flush=True)
    app.launch(server_name=host, server_port=port)
