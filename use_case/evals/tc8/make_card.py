"""TC8: write the adapter card for one trained adapter, from its saved runs. No model calls.

    python3 use_case/evals/tc8/make_card.py --name lfm350-r8 --base-dir <base model dir> --adapter-dir <adapter dir> \\
        --base-id LiquidAI/LFM2.5-350M --licence "LFM Open License v1.0" --rank 8 --closed <closed test.json> --candidate <ft test.json>

The card records the eval pair on the real-ticket test split (the number the challenge asks for) and says so in `notes`.
The weights are not committed; the card is, with the hash of the adapter file so a copy can be checked against it.
"""
import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from helpers.adapter import AdapterCard, fingerprint_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--base-dir", required=True, type=Path)
    ap.add_argument("--adapter-dir", required=True, type=Path)
    ap.add_argument("--base-id", required=True)
    ap.add_argument("--licence", required=True)
    ap.add_argument("--rank", required=True, type=int)
    ap.add_argument("--closed", required=True, type=Path)
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--notes", default="")
    a = ap.parse_args()
    cfg = json.loads((a.adapter_dir / "adapter_config.json").read_text())
    lp = cfg.get("lora_parameters", {})
    card = AdapterCard(name=a.name, base_model=a.base_id, base_licence=a.licence, rank=a.rank,
                       alpha=int(lp.get("scale", 2.0) * a.rank), target_modules=lp.get("keys", []))
    card.record_base(a.base_dir / "config.json")
    train = REPO / "use_case" / "data" / "tc8_train.jsonl"
    card.record_data(train, rows=sum(1 for _ in open(train)),
                     notes="703 verified synthetic pairs (634 train / 69 valid in the trainer's split, same data). Teacher: closed model; "
                           "kept only where the pipeline reached the generator's intended status. No real ticket text.")
    closed = json.loads(a.closed.read_text())["means"]["status_accuracy"]
    cand = json.loads(a.candidate.read_text())["means"]["status_accuracy"]
    card.record_eval(baseline=closed, candidate=cand, harness="use_case/evals/real_v08 (real-ticket test split, status_accuracy)")
    card.trained_at = "2026-12-07"
    card.notes = (a.notes + f" Weights not committed. adapters.safetensors sha256[:32]={fingerprint_file(a.adapter_dir / 'adapters.safetensors')}. "
                  "Trained with mlx_lm lora (all linear layers, mask_prompt, lr 2e-4, batch 4).").strip()
    out = REPO / "use_case" / "adapters" / a.name / "card.json"
    card.save(out)
    print(card)
    print("gaps:", card.gaps())


if __name__ == "__main__":
    main()
