"""TC8: one table from the saved runs. No model calls.

    python3 use_case/evals/tc8/summarize.py <results dir> [--copy-to use_case/evals/real_v08/results]

Prints right-of-29/180, over-grants, failed calls and p95 per run, and `compare()` against the closed run on the same split.
`--copy-to` copies each run's report (ids, labels, structured outputs, no ticket text) into the repo.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from helpers import harness  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("results", type=Path)
ap.add_argument("--copy-to", type=Path)
a = ap.parse_args()
closed = {s: harness.load(a.results / "closed_sonnet55" / f"endpoint_{s}.json") for s in ("dev", "test", "grid")}
print(f"{'run':26s} {'split':5s} {'right':>9s} {'over':>4s} {'failed':>6s} {'p95 s':>6s}  compare()")
for d in sorted(p for p in a.results.iterdir() if p.is_dir() and p.name != "sanity"):
    for s in ("dev", "test", "grid"):
        f = d / f"endpoint_{s}.json"
        if not f.exists():
            continue
        r = harness.load(f)
        right = round(r.means["status_accuracy"] * r.n)
        over = round((1 - r.means["no_over_privilege"]) * r.n)
        cs = r.meta.get("call_stats", {})
        verdict = "-" if d.name == "closed_sonnet55" else str(harness.compare(closed[s], r)).split("  ")[0]
        same = "" if d.name == "closed_sonnet55" or closed[s].fingerprint == r.fingerprint else " FINGERPRINT DIFFERS"
        print(f"{d.name:26s} {s:5s} {right:>4d}/{r.n:<4d} {over:>4d} {r.meta.get('failed', ''):>6} {cs.get('seconds_p95', ''):>6}  {verdict}{same}")
        if a.copy_to:
            (a.copy_to / d.name).mkdir(parents=True, exist_ok=True)
            shutil.copy(f, a.copy_to / d.name / f.name)
