"""The agent's tools. Each tool is a plain function with simple typed arguments, so Gemini
function calling can read its name, docstring and parameters directly.

All tools read from one AgentContext (the photo analysis + month), and every answer
includes the source labels the agent must cite.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from ..config import settings
from ..models import AnalysisResult, PhotoAnalysis, PlanPost
from ..rag.chunking import load_chunks
from .grounding import ungrounded_terms
from .schedule import (POSTS_PER_MONTH, SCHEDULE_SOURCE, month_label, parse_events, posting_slots,
                       theme_of_month)

FOOD = {"dish", "dessert"}
PLACE = {"interior", "table_setting"}
PEOPLE = {"chef_kitchen", "guests_dining"}


@dataclass
class AgentContext:
    month: str
    analysis: AnalysisResult
    search_fn: Callable | None = None           # injected: app.rag.store.search (tests use a fake)
    submitted: list[PlanPost] | None = None
    content_gaps: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    sources_seen: set[str] = field(default_factory=set)

    @property
    def candidates(self) -> dict[str, PhotoAnalysis]:
        return {p.photo_id: p for p in self.analysis.photos if p.status == "candidate"}


# ------------------------------------------------------------------ feed rules (used by tools + fallback)
def check_feed(ctx: AgentContext, photo_ids: list[str]) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). Errors block the plan, warnings are shown to the reviewer."""
    errors, warnings = [], []
    cands = ctx.candidates
    if len(photo_ids) != POSTS_PER_MONTH:
        errors.append(f"need exactly {POSTS_PER_MONTH} photos, got {len(photo_ids)}")
    if len(set(photo_ids)) != len(photo_ids):
        errors.append("the same photo is used twice")
    unknown = [p for p in photo_ids if p not in cands]
    if unknown:
        errors.append(f"not candidate photos: {unknown}")
    if errors:
        return errors, warnings

    cats = [cands[p].vision.category.value for p in photo_ids]
    for i in range(1, len(cats)):
        if cats[i] == cats[i - 1]:
            errors.append(f"posts {i} and {i + 1} are both '{cats[i]}' - alternate categories")
    food = sum(c in FOOD for c in cats)
    drinks = sum(c == "drink" for c in cats)
    places = sum(c in PLACE for c in cats)
    people = sum(c in PEOPLE for c in cats)
    if food < 2:
        warnings.append(f"only {food} dish/dessert posts (guideline: about 4)")
    if drinks < 1:
        warnings.append("no drink/wine post (guideline: 1-2)")
    if places > 2:
        warnings.append(f"{places} interior/table posts (guideline: 1-2)")
    if people < 1:
        warnings.append("no chef/people post (guideline: 1)")
    return errors, warnings


# ------------------------------------------------------------------ timing rules (enforced in code)
MIN_DAYS_BEFORE, MAX_DAYS_BEFORE = 3, 7


def _event_for(target: str, events: list[dict]) -> dict | None:
    t = target.lower()
    return next((e for e in events if e["name"].split(" (")[0].lower() in t), None)


def check_timing(ctx: AgentContext, target_events: list[str]) -> tuple[list[str], list[str]]:
    """Returns (errors, gaps). A post may never come after its event; too-late posts and
    events no slot can reach in time become gaps for the team."""
    errors: list[str] = []
    gaps: dict[str, str] = {}                     # one gap per event
    slots = [s.date() for s in posting_slots(ctx.month)]
    dated = [e for e in ctx.events if e["date"] and not e["closed"]]
    for i, target in enumerate(target_events[:len(slots)]):
        ev = _event_for(str(target), dated)
        if not ev:
            continue
        ev_date = date.fromisoformat(ev["date"])
        days = (ev_date - slots[i]).days
        if days < 0:
            errors.append(f"post {i + 1} ({slots[i]:%d %b}) targets '{ev['name']}' which is on {ev_date:%d %b} "
                          f"- a post cannot come after its event; pick another event/theme or slot")
        elif days < MIN_DAYS_BEFORE:
            gaps[ev["name"]] = (f"'{ev['name']}' ({ev_date:%d %b}): post on {slots[i]:%d %b} is only {days} day(s) "
                                f"before (rule: {MIN_DAYS_BEFORE}-{MAX_DAYS_BEFORE})")
    for ev in dated:
        ev_date = date.fromisoformat(ev["date"])
        if not any(MIN_DAYS_BEFORE <= (ev_date - s).days <= MAX_DAYS_BEFORE for s in slots):
            prefix = gaps.get(ev["name"], f"'{ev['name']}' ({ev_date:%d %b}): not covered")
            gaps[ev["name"]] = (f"{prefix}; no regular slot {MIN_DAYS_BEFORE}-{MAX_DAYS_BEFORE} days before "
                                f"- add an extra post or Story around {ev_date - timedelta(days=4):%d %b}")
    return errors, list(gaps.values())


# ------------------------------------------------------------------ tool factory
def build_tools(ctx: AgentContext) -> list[Callable]:

    def get_events_for_month() -> dict:
        """Get the events, holidays and theme of the planning month from the restaurant's events calendar."""
        label = f"events_calendar > {month_label(ctx.month)}"
        chunk = next((c for c in load_chunks(settings.knowledge_base_dir) if c.label == label), None)
        if chunk is None:
            return {"found": False, "message": f"No events found for {month_label(ctx.month)} in the knowledge base."}
        ctx.sources_seen.add(label)
        ctx.events = parse_events(chunk.content, ctx.month)
        return {"found": True, "source": label, "theme": theme_of_month(chunk.content),
                "events": ctx.events, "text": chunk.content}

    def search_knowledge_base(query: str, source: str) -> dict:
        """Search Chateau's knowledge base (brand voice, menu, personas, Instagram guidelines, events).
        Args:
            query: what you want to know, e.g. "target audience for January" or "grid rules".
            source: one of brand_voice, menu, personas, instagram_guidelines, events_calendar, or "any".
        """
        sources = None if source in ("", "any", None) else [source]
        res = ctx.search_fn(query, sources=sources)
        hits = [{"source": f"{h.source_id} > {h.section}", "score": h.score, "text": h.content[:700]}
                for h in res.hits]
        ctx.sources_seen.update(h["source"] for h in hits)
        return {"found": res.found, "message": res.message, "hits": hits}

    def get_photo_candidates() -> dict:
        """List the photos that passed quality and brand checks, best first, with category and description."""
        rows = []
        for p in ctx.candidates.values():
            v = p.vision
            rows.append({"photo_id": p.photo_id, "category": v.category.value, "score": p.final_score,
                         "description": v.description, "mood": v.mood,
                         "menu_match": v.menu_match, "review_flags": p.review_flags})
        rows.sort(key=lambda r: -r["score"])
        return {"count": len(rows), "candidates": rows}

    def get_posting_slots() -> dict:
        """Get the 8 publishing dates and times for the month, in posting order."""
        ctx.sources_seen.add(SCHEDULE_SOURCE)
        return {"source": SCHEDULE_SOURCE,
                "slots": [s.strftime("%a %d %b %Y %H:%M") for s in posting_slots(ctx.month)]}

    def check_feed_plan(photo_ids: list[str]) -> dict:
        """Check a proposed feed (8 photo_ids in posting order) against the grid rules before submitting."""
        errors, warnings = check_feed(ctx, photo_ids)
        return {"ok": not errors, "errors": errors, "warnings": warnings}

    def submit_plan(photo_ids: list[str], target_events: list[str], rationales: list[str],
                    sources: list[str], content_gaps: list[str]) -> dict:
        """Submit the final plan. All lists are in posting order and have 8 items.
        Args:
            photo_ids: the 8 chosen photo_ids, in posting order.
            target_events: for each post, the EXACT event name from get_events_for_month, or "Theme: ..." for
                posts that support the theme of the month rather than a specific event.
            rationales: for each post, one sentence on why this photo fits this slot and audience.
            sources: knowledge-base source labels you used, e.g. "events_calendar > January 2027".
            content_gaps: events/themes no photo can support and timing rules not met, as short
                instructions for the team. Empty list if nothing is missing.
        """
        errors, warnings = check_feed(ctx, photo_ids)
        if len(target_events) != len(photo_ids) or len(rationales) != len(photo_ids):
            errors.append("target_events and rationales must have one item per photo")
        if not ctx.events:
            get_events_for_month()                     # make sure dates are known even if the agent skipped it
        timing_errors, timing_gaps = check_timing(ctx, list(target_events))
        errors += timing_errors
        cands_all = ctx.candidates
        for i, (pid, target) in enumerate(zip(photo_ids, target_events)):
            if pid in cands_all:
                v = cands_all[pid].vision
                missing = ungrounded_terms(str(target), f"{v.description} {v.dish_guess or ''}")
                if missing:
                    errors.append(f"post {i + 1}: photo {pid} does not show {missing} needed for '{target}' - "
                                  f"use a photo that shows it, or a theme, and report the gap in content_gaps")
        bad_sources = [s for s in sources if s not in ctx.sources_seen]
        if bad_sources:
            errors.append(f"unknown sources (cite only labels returned by tools): {bad_sources}")
        if errors:
            return {"accepted": False, "errors": errors}

        slots = posting_slots(ctx.month)
        cands = ctx.candidates
        ctx.content_gaps = [g for g in content_gaps if str(g).strip()] + timing_gaps
        ctx.submitted = [
            PlanPost(order=i + 1, publish_at=slots[i].isoformat(), photo_id=pid, filename=cands[pid].filename,
                     category=cands[pid].vision.category.value, target_event=target_events[i],
                     rationale=rationales[i], sources=sorted(set(sources) | {SCHEDULE_SOURCE}),
                     review_flags=list(cands[pid].review_flags))
            for i, pid in enumerate(photo_ids)
        ]
        return {"accepted": True, "warnings": warnings}

    return [get_events_for_month, search_knowledge_base, get_photo_candidates,
            get_posting_slots, check_feed_plan, submit_plan]
