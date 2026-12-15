"""The full run: photos + month -> analysis -> plan -> captions -> strategy -> stored result.

Every stage is guarded: a failure is recorded in `errors`, later stages that can still work do,
and the status tells the reviewer what happened (completed / needs_review / failed).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .agent.planner import PlanningAgent
from .agent.schedule import parse_month
from .agent.writer import ContentWriter
from .models import RunResult
from .tools.analysis import exclude_used_photos, run_analysis

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_pipeline(paths: list[Path], month: str, run_id: str, model: str | None = None,
                 analyzer=None, agent: PlanningAgent | None = None, writer: ContentWriter | None = None,
                 save: bool = True, used_photos: dict[str, str] | None = None) -> RunResult:
    parse_month(month)                                   # raises ValueError on a bad month
    run = RunResult(run_id=run_id, month=month, status="processing", created_at=_now(),
                    photo_dir=str(paths[0].parent.resolve()) if paths else "")

    def stage(text: str) -> None:
        run.stage = text
        if save:
            db.save_run(run_id, run.status, run.model_dump(mode="json"), month=month)

    stage(f"Checking {len(paths)} photos (quality and brand fit)")

    # 1. photo analysis (quality + vision)
    try:
        run.analysis = run_analysis(paths, analyzer=analyzer, run_id=run_id, model=model)
        run.errors += run.analysis.errors
        run.model_calls += run.analysis.vision_calls
    except Exception as exc:  # noqa: BLE001
        log.exception("analysis failed")
        run.errors.append(f"photo analysis failed: {exc}")
        return _finish(run, save)
    if run.analysis.status == "failed":
        run.errors.append("photo analysis failed - see errors")
        return _finish(run, save)

    # photos approved in earlier plans are not reused
    if used_photos is None and save:
        try:
            used_photos = db.approved_photos(exclude_run_id=run_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not load approved photos: %s", exc)
    skipped = exclude_used_photos(run.analysis, used_photos or {})
    if skipped:
        log.info("run %s: %d photo(s) skipped, already approved in earlier plans", run_id, skipped)

    # 2. plan (agent)
    stage(f"Planning the feed from {run.analysis.candidates} candidate photos")
    agent = agent or PlanningAgent(model=model)
    run.plan = agent.plan(month, run.analysis)
    run.model_calls += run.plan.model_calls
    run.warnings += run.plan.warnings
    if not run.plan.posts:
        run.errors.append("no posts could be planned")
        return _finish(run, save)

    # 3. captions + 4. strategy
    stage("Writing captions and checking them against the brand rules")
    writer = writer or ContentWriter(model=model, search_fn=agent.search_fn)
    descriptions = {p.photo_id: " ".join(x for x in (p.vision.description, p.vision.dish_guess or "") if x)
                    for p in run.analysis.photos if p.vision}
    run.errors += writer.write_captions(run.plan, descriptions)
    stage("Writing the monthly strategy")
    try:
        run.strategy = writer.write_strategy(run.plan)
        run.warnings += run.strategy.issues
    except Exception as exc:  # noqa: BLE001
        log.exception("strategy failed")
        run.errors.append(f"strategy failed: {exc}")
    run.model_calls += writer.calls
    return _finish(run, save)


def _finish(run: RunResult, save: bool) -> RunResult:
    if run.plan is None or not run.plan.posts:
        run.status = "failed"
    elif (run.errors or run.warnings or run.plan.status != "completed" or run.strategy is None
          or any(p.caption_issues or not p.caption for p in run.plan.posts)):
        run.status = "needs_review"
    else:
        run.status = "completed"
    run.stage = ""
    run.finished_at = _now()
    if save:
        db.save_run(run.run_id, run.status, run.model_dump(mode="json"), month=run.month)
    log.info("run %s finished: %s (%d model calls)", run.run_id, run.status, run.model_calls)
    return run
