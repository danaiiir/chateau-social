"""Run the Step 4 analysis on a folder of photos and compare with eval/labels.csv.

Examples (from the backend folder, venv active):
    python -m scripts.analyze_folder ../test_photos --quality-only
    python -m scripts.analyze_folder ../test_photos
    python -m scripts.analyze_folder ../test_photos --quality-model     # use GEMINI_MODEL_QUALITY
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from app.config import REPO_DIR, settings
from app.tools.analysis import run_analysis


def load_labels(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig") as f:
        return {row["filename"].strip(): row["expected"].strip().lower() for row in csv.DictReader(f)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--quality-only", action="store_true", help="only OpenCV checks, no Gemini calls")
    ap.add_argument("--quality-model", action="store_true", help="use GEMINI_MODEL_QUALITY instead of GEMINI_MODEL")
    ap.add_argument("--labels", type=Path, default=REPO_DIR / "eval" / "labels.csv")
    args = ap.parse_args()

    paths = sorted(p for p in args.folder.iterdir() if p.is_file() and not p.name.startswith("."))
    if not paths:
        print(f"No files in {args.folder}")
        return 1
    model = settings.gemini_model_quality if args.quality_model else settings.gemini_model
    print(f"Analysing {len(paths)} files  (vision: {'off' if args.quality_only else model})\n")

    t0 = time.time()
    res = run_analysis(paths, quality_only=args.quality_only, model=model)
    took = time.time() - t0

    print(f"{'status':10} {'score':>5} {'qual':>5} {'aes':>4} {'brand':>5} {'cat':14} file / reason")
    for p in res.photos:
        v = p.vision
        aes = f"{v.aesthetic_score:g}" if v else "-"
        brand = f"{v.brand_fit:g}" if v else "-"
        cat = v.category.value if v else "-"
        note = p.reject_reason or "; ".join(p.review_flags) or (v.description if v else "")
        print(f"{p.status:10} {p.final_score:5.1f} {p.quality.quality_score:5.1f} {aes:>4} {brand:>5} {cat:14} "
              f"{p.filename[:45]}\n{'':48}{note[:110]}")

    print(f"\nStatus: {res.status} | {res.passed_quality}/{res.total} passed quality | "
          f"{res.sent_to_vision} sent to vision | {res.candidates} candidates | "
          f"{res.vision_calls} Gemini calls, {res.cache_hits} cache hits | {took:.1f}s")
    for e in res.errors:
        print("ERROR:", e)

    # ---- compare with your labels
    labels = load_labels(args.labels)
    if labels:
        agree = total = 0
        print(f"\nComparison with {args.labels.name} (select = should be a candidate, reject = should not):")
        for p in res.photos:
            exp = labels.get(p.filename)
            if exp not in ("select", "reject"):
                continue
            total += 1
            got = "select" if p.status == "candidate" else "reject"
            if got == exp:
                agree += 1
            else:
                print(f"  MISMATCH {p.filename[:45]:45} expected {exp}, got {p.status} "
                      f"({p.reject_reason or 'score ' + str(p.final_score)})")
        if total:
            print(f"  Agreement: {agree}/{total} = {agree / total:.0%}")

    # ---- save results for the evaluation report
    out_dir = REPO_DIR / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = "quality" if args.quality_only else model
    (out_dir / f"step4_{tag}_{stamp}.json").write_text(res.model_dump_json(indent=2), encoding="utf-8")
    print(f"\nSaved eval/results/step4_{tag}_{stamp}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
