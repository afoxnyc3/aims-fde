"""TC8: turn the synthetic tickets into training pairs, using the closed model as the teacher and the pipeline as the check.

    cd 01_Product_Engineering/challenge
    ONBOARDING_STANDARD=<path to the v0.5 standard> LLM_MODEL=openrouter/anthropic/claude-sonnet-5.5 \\
      uv run --env-file <.env> python ../../use_case/evals/tc8/label_train.py

For each ticket in `use_case/data/tc8_train_tickets.jsonl` it makes the app's own extraction call, with
the app's own system prompt, and keeps the pair only if the whole pipeline, run on that extraction,
reaches the status the generator meant. A ticket the teacher read differently, or one the generator
mislabelled, is dropped and counted: it is neither trained on nor patched.

The training file holds one `{"messages": [system, user, assistant]}` per line, the shape `mlx_lm.lora`
and `unsloth train` both take. The system and user messages are byte-for-byte what the app sends, so the
fine-tune learns the call it will actually be asked to answer. There is no `why` field and no tool
call: the assistant message is the extraction JSON and nothing else.

Synthetic tickets and model output only; no real ticket text is read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

USE_CASE = Path(__file__).resolve().parents[2]
CHALLENGE = USE_CASE.parent / "01_Product_Engineering" / "challenge"
sys.path[:0] = [str(CHALLENGE), str(USE_CASE.parent)]

TICKETS = USE_CASE / "data" / "tc8_train_tickets.jsonl"
OUT = USE_CASE / "data" / "tc8_train.jsonl"
REJECTED = USE_CASE / "data" / "tc8_train_rejected.jsonl"

_local = threading.local()


def install_capture():
    """Record the messages and reply of the extraction call made on this thread."""
    import llm
    real = llm.stream_reply

    def capture(message, history=None, **kw):
        last = ""
        for text in real(message, history, **kw):
            last = text
            yield text
        _local.call = {"system": kw.get("system_prompt"), "user": message, "reply": last}
    llm.stream_reply = capture


def ticket_request(row: dict):
    from schema import Request
    t = row["ticket"]
    text = (f"Issue type: {t['issue_type']}\nSummary: {t['summary']}\nJob title: {t.get('job_title') or ''}\n"
            f"Location: {t.get('location') or ''}\n\n{t.get('description') or ''}")
    return Request(ticket_ref=row["id"], ticket_text=text, comments=[], issue_type=t.get("issue_type"))


def label(row: dict) -> dict:
    from onboarding import ExtractedTicket
    from schema import solve
    _local.call = None
    try:
        resp = solve(ticket_request(row)).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        return {"row": row, "error": f"{type(exc).__name__}"}
    call = _local.call
    if not call:
        return {"row": row, "error": "no extraction call recorded"}
    try:
        facts = ExtractedTicket.model_validate_json(call["reply"])
    except Exception:  # noqa: BLE001
        return {"row": row, "error": "teacher reply did not validate"}
    return {"row": row, "status": resp.get("status"), "reason": resp.get("review_reason"),
            "missing": resp.get("missing_fields") or [], "call": call, "facts": facts.model_dump(mode="json")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickets", type=Path, default=TICKETS)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    import litellm
    litellm.request_timeout = 90
    install_capture()
    rows = [json.loads(line) for line in a.tickets.read_text().splitlines() if line.strip()]
    if a.limit:
        rows = rows[: a.limit]
    kept, rejected, why = [], [], Counter()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, res in enumerate(ex.map(label, rows), 1):
            row = res["row"]
            if "error" in res:
                why[res["error"]] += 1
                rejected.append({"id": row["id"], "case": row["case"], "problem": res["error"]})
            elif res["status"] != row["expected_status"] or (
                    row["expected_status"] == "human_review" and res["reason"] != row["expected_reason"]):
                why["pipeline disagrees with the generator's claim"] += 1
                rejected.append({"id": row["id"], "case": row["case"], "claimed": [row["expected_status"], row["expected_reason"]],
                                 "got": [res["status"], res["reason"]], "missing": res["missing"]})
            else:
                target = json.dumps(res["facts"], separators=(",", ":"), ensure_ascii=False)
                kept.append({"id": row["id"], "case": row["case"], "messages": [
                    {"role": "system", "content": res["call"]["system"]},
                    {"role": "user", "content": res["call"]["user"]},
                    {"role": "assistant", "content": target}]})
            if i % 50 == 0:
                print(f"  {i}/{len(rows)} kept {len(kept)}", flush=True)
    a.out.write_text("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in kept))
    REJECTED.write_text("".join(json.dumps(r) + "\n" for r in rejected))
    digest = hashlib.sha256(a.out.read_bytes()).hexdigest()[:32]
    print(f"kept {len(kept)} of {len(rows)} -> {a.out} (sha256 {digest})")
    print("dropped:", dict(why))
    print("dropped by case:", dict(Counter(r["case"] for r in rejected)))


if __name__ == "__main__":
    main()
