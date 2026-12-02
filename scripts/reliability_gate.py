"""Run the golden-query evaluation and enforce the no-regression gate.

    python scripts/reliability_gate.py                 # exits 1 if any metric drops below the baseline
    python scripts/reliability_gate.py --update-baseline --note "why"   # owner-approved baseline change
    python scripts/reliability_gate.py --semantic      # also plug in the MiniLM embedder (needs sentence-transformers)
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thrive_v2.evaluation import compare_to_baseline, evaluate, load_golden, save_baseline  # noqa: E402
from thrive_v2.ingest import load_legacy_csv  # noqa: E402
from thrive_v2.retrieval import Searcher  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "thrive_live_snapshot.csv"))
    ap.add_argument("--golden", default=str(ROOT / "data" / "golden" / "golden.csv"))
    ap.add_argument("--baseline", default=str(ROOT / "data" / "golden" / "baseline.json"))
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--note", default="")
    ap.add_argument("--semantic", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    records, stats = load_legacy_csv(args.data)
    embedder = None
    if args.semantic:
        from thrive_v2.retrieval.embedder import SentenceTransformerEmbedder
        embedder = SentenceTransformerEmbedder()
    mode = "semantic" if embedder else "lexical"
    rep = evaluate(Searcher(records, embedder), load_golden(args.golden))

    print(f"data: {dict(stats)}   mode: {mode}")
    for m, v in rep.metrics.items():
        print(f"  {m:20} {v:.3f}  (n={rep.counts[m]})")
    print(f"  golden rows: {rep.golden_rows}")
    if rep.failures and (args.verbose or not args.update_baseline):
        print("misses:")
        for f in rep.failures:
            print("  -", f)
    if rep.soft:
        print(f"negatives answered with a low-confidence list: {len(rep.soft)}")

    if args.update_baseline:
        save_baseline(rep, args.baseline, args.note, mode)
        print(f"baseline written to {args.baseline}")
        return 0
    base_path = Path(args.baseline)
    if not base_path.exists():
        print("no baseline yet; run with --update-baseline")
        return 1
    problems = compare_to_baseline(rep, json.loads(base_path.read_text()), mode)
    if problems:
        print("GATE FAILED:")
        for p in problems:
            print("  -", p)
        return 1
    print("GATE PASSED (no metric below baseline)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
