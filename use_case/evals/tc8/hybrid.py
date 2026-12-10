"""TC8: hybrid routing, computed offline from saved runs. No model calls.

Rule: the open model answers first. Whatever it would *grant* (status recommended) or could not read (failed) goes to
the closed model, and the closed model's answer stands. Everything else (ask, human review, ignore) keeps the open
model's answer, because each of those already ends at a person or at nothing.

    python3 use_case/evals/tc8/hybrid.py <closed.json> <open.json> [<closed.json> <open.json> ...]

Reports, per pair: status accuracy of the hybrid, over-grants, and the share of tickets that still needed the closed model.
Over-grants for the hybrid are the open model's kept answers that are not recommendations (none by construction) plus the
closed model's own over-grants on the tickets it received.
"""
import json
import sys


def load(path):
    return {r["input"]: r for r in json.load(open(path))["results"]}


def status(r):
    try:
        return json.loads(r["actual"]).get("status")
    except (TypeError, ValueError):
        return None


def main(args):
    for closed_path, open_path in zip(args[::2], args[1::2]):
        closed, opened = load(closed_path), load(open_path)
        right = over = sent = 0
        for ref, c in closed.items():
            o = opened[ref]
            use_closed = status(o) in ("recommended", "failed", None)
            r = c if use_closed else o
            sent += use_closed
            right += r["scores"]["status_accuracy"] == 1.0
            over += r["scores"]["no_over_privilege"] < 1.0
        n = len(closed)
        print(f"{open_path.split('/')[-2]} {open_path.split('_')[-1][:4] if False else ''} n={n}: hybrid right {right}/{n} ({right / n:.3f}), over-grants {over}, "
              f"sent to the closed model {sent}/{n} ({sent / n:.0%})")


if __name__ == "__main__":
    main(sys.argv[1:])
