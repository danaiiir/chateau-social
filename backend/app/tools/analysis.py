"""Step 4 pipeline: quality (all photos) -> vision (best N) -> combined score + status per photo.

Selection of the final 8 and the feed order happen later (Step 6, the agent).
"""
from __future__ import annotations

import uuid
from pathlib import Path

from ..config import settings
from ..models import AnalysisResult, PhotoAnalysis, PhotoCategory, QualityReport, VisionItem
from .quality import analyze_quality
from .vision import VisionAnalyzer

POSTS_PER_MONTH = 8
FOOD = {PhotoCategory.dish, PhotoCategory.dessert}


def final_score(q: QualityReport, v: VisionItem) -> float:
    """0-100: objective quality 30%, aesthetics 35%, brand fit 35%."""
    return round(0.30 * q.quality_score + 0.35 * v.aesthetic_score * 10 + 0.35 * v.brand_fit * 10, 1)


def decide(q: QualityReport, v: VisionItem | None, sent: bool, quality_only: bool = False) -> PhotoAnalysis:
    pa = PhotoAnalysis(photo_id=q.photo_id, filename=q.filename, quality=q, vision=v)
    if not q.passed:
        pa.reject_reason = "; ".join(q.issues) or "failed quality checks"
        return pa
    if quality_only:
        pa.status = "quality_ok"
        return pa
    if not sent:
        pa.reject_reason = f"passed quality but not in the top {settings.vision_top_n} by quality score"
        return pa
    if v is None:
        pa.status = "review"
        pa.review_flags.append("vision analysis failed — check manually")
        return pa
    if not v.is_restaurant_content or v.category == PhotoCategory.other:
        pa.reject_reason = f"not restaurant content: {v.description}"
        return pa
    if v.brand_fit < settings.min_brand_fit:
        pa.reject_reason = f"off-brand (brand fit {v.brand_fit:g}/10): {v.description}"
        return pa

    pa.final_score = final_score(q, v)
    pa.status = "candidate"
    if v.confidence < settings.review_confidence:
        pa.review_flags.append(f"low confidence ({v.confidence:.2f})")
    if v.category in FOOD and not v.menu_match:
        pa.review_flags.append("dish not found on the menu — caption must not name it")
    if v.menu_match:
        pa.review_flags.append(f"menu match '{v.menu_match}' - confirm before the caption names this dish")
    return pa


def run_analysis(paths: list[Path], quality_only: bool = False, model: str | None = None,
                 analyzer: VisionAnalyzer | None = None, run_id: str | None = None) -> AnalysisResult:
    run_id = run_id or uuid.uuid4().hex[:12]
    reports = analyze_quality(paths)
    by_id = {r.photo_id: r for r in reports}
    path_of = {f"p{i + 1:02d}": p for i, p in enumerate(paths)}

    passed = sorted((r for r in reports if r.passed), key=lambda r: -r.quality_score)
    to_vision = [] if quality_only else passed[: settings.vision_top_n]

    vision: dict[str, VisionItem] = {}
    errors: list[str] = []
    calls = hits = 0
    if to_vision:
        analyzer = analyzer or VisionAnalyzer(model=model)
        try:
            vision, errors = analyzer.analyze([(r.photo_id, path_of[r.photo_id], r.sha256) for r in to_vision])
        except Exception as exc:  # noqa: BLE001 — e.g. missing API key
            errors.append(f"vision step failed: {exc}")
        calls, hits = analyzer.calls, analyzer.cache_hits

    sent_ids = {r.photo_id for r in to_vision}
    photos = [decide(by_id[pid], vision.get(pid), pid in sent_ids, quality_only) for pid in by_id]
    order = {"candidate": 0, "quality_ok": 0, "review": 1, "rejected": 2}
    photos.sort(key=lambda p: (order.get(p.status, 3), -p.final_score, -p.quality.quality_score))

    candidates = sum(p.status == "candidate" for p in photos)
    if quality_only:
        status = "completed"
    elif to_vision and not vision:
        status = "failed"
    elif candidates < POSTS_PER_MONTH or errors or any(p.status == "review" for p in photos):
        status = "needs_review"
    else:
        status = "completed"

    return AnalysisResult(
        run_id=run_id, total=len(paths), passed_quality=len(passed), sent_to_vision=len(to_vision),
        candidates=candidates, vision_calls=calls, cache_hits=hits, photos=photos, errors=errors, status=status,
    )


def exclude_used_photos(result: AnalysisResult, used: dict[str, str]) -> int:
    """Photos already approved in another plan are not offered again. Returns how many were skipped."""
    skipped = 0
    for p in result.photos:
        where = used.get(p.quality.sha256)
        if p.status == "candidate" and where:
            p.status = "rejected"
            p.reject_reason = f"already approved in the {where}"
            skipped += 1
    result.candidates -= skipped
    order = {"candidate": 0, "quality_ok": 0, "review": 1, "rejected": 2}
    result.photos.sort(key=lambda p: (order.get(p.status, 3), -p.final_score, -p.quality.quality_score))
    return skipped
