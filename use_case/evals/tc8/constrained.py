"""TC8: does a schema-constrained decoder close the prompted model's gap without training?

The untuned open model reads the ticket into well-formed JSON but invents keys the schema forbids, leaves required ones
out and gets types wrong, so every extraction was rejected. A constrained decoder cannot emit those. This asks whether
that alone is enough. Three steps, because the decoder (outlines) lives in its own environment:

  1. capture   (project env)  the exact prompt the app sends for each held-out ticket
  2. generate  (outlines env) the untuned model's reply, with decoding constrained to ExtractedTicket's JSON schema
  3. replay    (project env)  feed each constrained reply to the real solve() and record the status

    cd 01_Product_Engineering/challenge
    ONBOARDING_STANDARD=<standard> LLM_MODEL=openai/x uv run python ../../use_case/evals/tc8/constrained.py capture --out prompts.json
    <outlines venv>/bin/python use_case/evals/tc8/constrained.py generate --prompts prompts.json --model <untuned base> --out replies.json
    ONBOARDING_STANDARD=<standard> LLM_MODEL=openai/x uv run python ../../use_case/evals/tc8/constrained.py replay --replies replies.json --out run.json
    python3 use_case/evals/tc8/heldout.py score <closed.json> <run.json>

Synthetic tickets only.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

USE_CASE = Path(__file__).resolve().parents[2]
TICKETS = USE_CASE / "evals" / "real_v08" / "heldout" / "tickets.jsonl"


def key(message: str, system: str) -> str:
    return hashlib.sha256((system + "\x00" + message).encode()).hexdigest()[:24]


def _challenge():
    sys.path[:0] = [str(USE_CASE.parent / "01_Product_Engineering" / "challenge"), str(USE_CASE.parent)]


def _request(row):
    from schema import Request

    t = row["ticket"]
    text = (f"Issue type: {t['issue_type']}\nSummary: {t['summary']}\nJob title: {t.get('job_title') or ''}\n"
            f"Location: {t.get('location') or ''}\n\n{t.get('description') or ''}")
    return Request(ticket_ref=row["id"], ticket_text=text, comments=[], issue_type=t.get("issue_type"))


def _rows():
    return [json.loads(line) for line in TICKETS.read_text().splitlines() if line.strip()]


def capture(out):
    _challenge()
    import llm
    from onboarding import ExtractedTicket
    from schema import solve

    seen = {}

    def stub(message, history=None, *, system_prompt=None, **kw):
        seen["last"] = {"message": message, "system": system_prompt}
        yield "{}"

    llm.stream_reply = stub
    prompts = {}
    for row in _rows():
        seen.clear()
        solve(_request(row))
        if "last" in seen:
            prompts[row["id"]] = seen["last"]
    Path(out).write_text(json.dumps({"schema": ExtractedTicket.model_json_schema(), "prompts": prompts}))
    print(f"captured {len(prompts)} prompts")


def generate(prompts, model_path, out):
    import mlx_lm
    import outlines
    from outlines.types import JsonSchema

    data = json.loads(Path(prompts).read_text())
    model, tok = mlx_lm.load(model_path)
    gen = outlines.from_mlxlm(model, tok)
    schema = JsonSchema(json.dumps(data["schema"]))
    replies, secs = {}, []
    for i, (tid, p) in enumerate(data["prompts"].items()):
        chat = tok.apply_chat_template([{"role": "system", "content": p["system"]}, {"role": "user", "content": p["message"]}],
                                       add_generation_prompt=True, tokenize=False)
        t0 = time.time()
        replies[key(p["message"], p["system"])] = gen(chat, schema, max_tokens=1600)
        secs.append(time.time() - t0)
        if i % 30 == 0:
            print(i, round(secs[-1], 2), flush=True)
    Path(out).write_text(json.dumps({"replies": replies, "seconds_mean": sum(secs) / len(secs)}))
    print(f"generated {len(replies)} replies, mean {sum(secs) / len(secs):.2f}s")


def replay(replies_path, out):
    _challenge()
    import llm
    from schema import solve

    rep = json.loads(Path(replies_path).read_text())["replies"]

    def stub(message, history=None, *, system_prompt=None, **kw):
        yield rep.get(key(message, system_prompt), "")

    llm.stream_reply = stub
    results = []
    for row in _rows():
        t0 = time.time()
        r = solve(_request(row))
        results.append({"id": row["id"], "expected": row["expected_status"], "status": r.status.value if hasattr(r.status, "value") else str(r.status),
                        "seconds": round(time.time() - t0, 3)})
    Path(out).write_text(json.dumps({"tag": "untuned_constrained", "n": len(results), "results": results}, indent=1))
    print(f"replayed {len(results)}, {sum(x['status'] == 'failed' for x in results)} failed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["capture", "generate", "replay"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompts")
    ap.add_argument("--model")
    ap.add_argument("--replies")
    a = ap.parse_args()
    if a.cmd == "capture":
        capture(a.out)
    elif a.cmd == "generate":
        generate(a.prompts, a.model, a.out)
    else:
        replay(a.replies, a.out)
