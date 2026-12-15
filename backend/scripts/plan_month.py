"""Step 6a: analyse a photo folder (cached) and let the agent plan the month.

Run from backend:   python -m scripts.plan_month ../test_photos --month 2027-01
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from app.agent.planner import PlanningAgent
from app.config import REPO_DIR, settings
from app.tools.analysis import run_analysis


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--month", default="2027-01")
    ap.add_argument("--quality-model", action="store_true", help="use GEMINI_MODEL_QUALITY for the agent")
    args = ap.parse_args()

    paths = sorted(p for p in args.folder.iterdir() if p.is_file() and not p.name.startswith("."))
    analysis = run_analysis(paths)
    print(f"Photo analysis: {analysis.candidates} candidates "
          f"({analysis.vision_calls} vision calls, {analysis.cache_hits} from cache)\n")

    model = settings.gemini_model_quality if args.quality_model else settings.gemini_model
    plan = PlanningAgent(model=model).plan(args.month, analysis)

    print("AGENT TRACE")
    for s in plan.trace:
        print(f"  {s.step:>2}. {s.tool:22} {str(s.args)[:60]:60} -> {s.summary[:90]}")

    print(f"\nPLAN {plan.month}  status={plan.status}  fallback={plan.used_fallback}  model calls={plan.model_calls}")
    for p in plan.posts:
        when = datetime.fromisoformat(p.publish_at).strftime("%a %d %b %H:%M")
        print(f"  {p.order}. {when}  {p.category:14} {p.filename[:38]:38}  event: {p.target_event}")
        print(f"     why: {p.rationale}")
        if p.review_flags:
            print(f"     review: {'; '.join(p.review_flags)}")
    if plan.posts:
        print(f"  sources: {', '.join(plan.posts[0].sources)}")
    for g in plan.content_gaps:
        print("GAP:", g)
    for w in plan.warnings:
        print("WARNING:", w)

    out = REPO_DIR / "eval" / "results" / f"plan_{args.month}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    print(f"\nSaved {out.relative_to(REPO_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
