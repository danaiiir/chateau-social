"""Step 6b: the full run from a folder: analysis -> plan -> captions -> strategy (saved in the database).

Run from backend:   python -m scripts.run_month ../test_photos --month 2027-01
"""
from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime
from pathlib import Path

from app.config import REPO_DIR, settings
from app.db import init_db
from app.pipeline import run_pipeline


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--month", default="2027-01")
    ap.add_argument("--quality-model", action="store_true", help="use GEMINI_MODEL_QUALITY")
    args = ap.parse_args()

    init_db()
    paths = sorted(p for p in args.folder.iterdir() if p.is_file() and not p.name.startswith("."))
    model = settings.gemini_model_quality if args.quality_model else None
    run = run_pipeline(paths, args.month, run_id=uuid.uuid4().hex[:12], model=model)

    print(f"RUN {run.run_id}  month={run.month}  status={run.status}  model calls={run.model_calls}\n")
    if run.plan:
        for p in run.plan.posts:
            when = datetime.fromisoformat(p.publish_at).strftime("%a %d %b %H:%M")
            print(f"--- Post {p.order} | {when} | {p.category} | {p.filename}")
            print(f"    target: {p.target_event}")
            print("    " + p.caption.replace("\n", "\n    "))
            print(f"    {' '.join(p.hashtags)}")
            print(f"    sources: {', '.join(p.caption_sources)}")
            for f in p.review_flags:
                print(f"    REVIEW: {f}")
            print()
    if run.strategy:
        s = run.strategy
        print(f"=== STRATEGY {s.month}\n{s.summary}\n")
        print("Audiences:"); [print(f"  - {a.persona}: {a.why}") for a in s.audiences]
        print("Events:   ", "; ".join(s.events))
        print("Goals:"); [print(f"  - {g}") for g in s.goals]
        print("KPIs:     ", "; ".join(s.kpis))
        print("Pillars:  ", "; ".join(s.content_pillars))
        print("Sources:  ", ", ".join(s.sources_used))
        print("To do:"); [print(f"  - {t}") for t in s.todo]
    for w in run.warnings:
        print("WARNING:", w)
    for e in run.errors:
        print("ERROR:", e)

    out = REPO_DIR / "eval" / "results" / f"run_{args.month}_{run.run_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    print(f"\nSaved {out.relative_to(REPO_DIR)}  (also in the database: GET /api/runs/{run.run_id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
