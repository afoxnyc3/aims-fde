"""TC8: score the hybrid on fresh synthetic tickets that played no part in choosing the routing rule.

The hybrid rule was written after the over-grants were seen on dev, test and grid, and the grid shares vocabulary
with the training data. So those numbers are post-hoc. This script makes tickets that were in none of those sets:

    python3 use_case/evals/tc8/heldout.py gen                        # fresh tickets, new seed, disjoint from training and grid
    cd 01_Product_Engineering/challenge
    ONBOARDING_STANDARD=<standard> LLM_MODEL=<model> [LLM_API_BASE=<url>] OPENAI_API_KEY=local \\
      uv run python ../../use_case/evals/tc8/heldout.py run --tag closed|ft_lfm12_r16 --out <file>
    python3 use_case/evals/tc8/heldout.py score <closed.json> <open.json>

The label is the generator's `expected_status`, a claim and not a human label, so this measures agreement with the
generator. The closed model's own score on the same tickets is the ceiling to read the others against. "Over-grant"
here means the ticket was recommended when the generator meant something else. Synthetic tickets only; no real text.
"""
import argparse
import importlib.util
import json
import random
import sys
import time
from pathlib import Path

USE_CASE = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SEED = 20261210  # the training set used 20261207
TICKETS = USE_CASE / "evals" / "real_v08" / "heldout" / "tickets.jsonl"
QUOTA = {"recommended": 50, "human_review": 50, "needs_information": 50, "ignored": 30}


def _gt():
    spec = importlib.util.spec_from_file_location("gen_train", HERE / "gen_train.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def gen():
    gt = _gt()
    rows = gt.build(SEED)
    keys = set()
    for p in (USE_CASE / "data" / "tc8_train_tickets.jsonl", USE_CASE / "evals" / "real_v03" / "grid.jsonl"):
        keys |= {gt.text_key(json.loads(line)["ticket"]) for line in p.read_text().splitlines() if line.strip()}
    fresh = [r for r in rows if gt.text_key(r["ticket"]) not in keys]
    print(f"generated {len(rows)}, dropped {len(rows) - len(fresh)} that match a training or grid ticket")
    rng = random.Random(SEED)
    out = []
    for status, n in QUOTA.items():
        pool = [r for r in fresh if r["expected_status"] == status]
        rng.shuffle(pool)
        out += pool[:n]
    TICKETS.parent.mkdir(parents=True, exist_ok=True)
    TICKETS.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in out))
    print(f"wrote {len(out)} tickets to {TICKETS.relative_to(USE_CASE.parent)}")


def run(tag, out, workers):
    sys.path[:0] = [str(USE_CASE.parent / "01_Product_Engineering" / "challenge"), str(USE_CASE.parent)]
    from concurrent.futures import ThreadPoolExecutor

    from schema import Request, solve

    def one(row):
        t = row["ticket"]
        text = (f"Issue type: {t['issue_type']}\nSummary: {t['summary']}\nJob title: {t.get('job_title') or ''}\n"
                f"Location: {t.get('location') or ''}\n\n{t.get('description') or ''}")
        t0 = time.time()
        try:
            r = solve(Request(ticket_ref=row["id"], ticket_text=text, comments=[], issue_type=t.get("issue_type")))
            status = r.status.value if hasattr(r.status, "value") else str(r.status)
        except Exception as exc:  # noqa: BLE001
            status = f"error:{type(exc).__name__}"
        return {"id": row["id"], "expected": row["expected_status"], "status": status, "seconds": round(time.time() - t0, 3)}

    rows = [json.loads(line) for line in TICKETS.read_text().splitlines() if line.strip()]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, rows))
    Path(out).write_text(json.dumps({"tag": tag, "n": len(results), "results": results}, indent=1))
    print(f"{tag}: {len(results)} tickets, {sum(r['status'] == 'failed' for r in results)} failed")


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(0.95 * len(xs)))]


def score(closed_path, open_path):
    closed = {r["id"]: r for r in json.loads(Path(closed_path).read_text())["results"]}
    opened = {r["id"]: r for r in json.loads(Path(open_path).read_text())["results"]}
    ids = sorted(set(closed) & set(opened))

    def tally(pick):
        right = over = 0
        for i in ids:
            s = pick(i)
            right += s == closed[i]["expected"]
            over += s == "recommended" and closed[i]["expected"] != "recommended"
        return right, over

    # The routing rule from hybrid.py: the open model answers first; a grant, or a ticket it could not read,
    # goes to the closed model and the closed answer stands. Everything else keeps the open answer.
    def hybrid(i):
        return closed[i]["status"] if opened[i]["status"] in ("recommended", "failed") else opened[i]["status"]

    sent = sum(opened[i]["status"] in ("recommended", "failed") for i in ids)
    n = len(ids)
    print(f"n={n} fresh synthetic tickets (generator labels, so read against the closed ceiling)")
    for name, pick in (("closed", lambda i: closed[i]["status"]), ("open fine-tuned", lambda i: opened[i]["status"]),
                       ("hybrid", hybrid)):
        r, o = tally(pick)
        print(f"  {name:16s} right {r}/{n} ({r / n:.3f})  over-grants {o}")
    print(f"  hybrid sent {sent}/{n} ({sent / n:.0%}) to the closed model")
    print(f"  p95 s: closed {p95([closed[i]['seconds'] for i in ids])}, open {p95([opened[i]['seconds'] for i in ids])}")
    fails = sum(opened[i]["status"] == "failed" for i in ids)
    print(f"  open model failed {fails}/{n} extractions")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["gen", "run", "score"])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--tag")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "gen":
        gen()
    elif a.cmd == "run":
        run(a.tag, a.out, a.workers)
    else:
        score(*a.files)
