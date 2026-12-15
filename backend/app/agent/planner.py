"""Step 6a — the planning agent.

Gemini decides which tools to call and in which order (function calling, manual loop so every
step is logged in the trace). The plan is only accepted through `submit_plan`, which enforces the
feed rules in code. If the agent fails, a deterministic fallback plan is produced and flagged.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from ..config import settings
from ..models import AgentStep, AnalysisResult, MonthPlan, PlanPost
from ..tools.vision import RateLimiter, _retryable
from .schedule import POSTS_PER_MONTH, SCHEDULE_SOURCE, month_label, posting_slots
from .tools import AgentContext, build_tools, check_feed

log = logging.getLogger(__name__)
MAX_STEPS = 12
AGENT_PROMPT_VERSION = "a4"

SYSTEM_PROMPT = """You are the social media planner for CHATEAU, a fine-dining restaurant in Thessaloniki.
Plan the Instagram feed for {month}: exactly 8 posts (2 per week) using ONLY the candidate photos.

Work step by step with your tools:
1. get_events_for_month - the occasions and theme of the month.
2. search_knowledge_base - the target audience (personas) and the grid rules (instagram_guidelines).
3. get_photo_candidates and get_posting_slots.
4. Choose 8 photos and their order: alternate categories (never the same category twice in a row),
   mix dishes, drinks, atmosphere and people, prefer higher scores, and match each photo to the
   event or theme of its date (event posts 3-7 days BEFORE the event; the restaurant is closed on 1 January).
5. check_feed_plan, fix any errors, then submit_plan.

Rules:
- Use only events, dates and facts returned by the tools. Never invent events or dishes.
- A photo can only target an event about a specific food (e.g. truffle season) if its description
  shows that food; submit_plan rejects it otherwise. Use a theme instead and report the gap.
- A rationale may only claim what the photo's description actually shows. Do not link a photo to an
  ingredient or event it does not show (e.g. no "truffle" unless truffle is visible).
- Never name a menu dish in a rationale: menu matches are unconfirmed. Describe the photo instead.
- target_events: use the EXACT event name from get_events_for_month, or "Theme: ..." for theme posts.
- Timing: an event post must come 3-7 days BEFORE the event date and never after it (submit_plan
  rejects posts after their event). Season-long events without a date (e.g. Vasilopita season) belong
  in the first half of the month.
- content_gaps: list every event or theme of the month that NO candidate photo can support, and any
  timing rule you could not meet, as a short instruction for the team (e.g. "No truffle photo - shoot
  the Celeriac & Truffle course before 15 Jan"). Use an empty list only if nothing is missing.
- If the knowledge base has no information you need, say so instead of guessing.
- In submit_plan, `sources` must be the exact source labels returned by the tools.
"""


class PlanningAgent:
    def __init__(self, client: Any = None, model: str | None = None, search_fn: Callable | None = None):
        self._client = client
        self.model = model or settings.gemini_model
        self.search_fn = search_fn
        self.limiter = RateLimiter(settings.gemini_rpm)
        self.calls = 0

    @property
    def client(self):
        if self._client is None:
            if not settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not set in .env")
            from google import genai
            self._client = genai.Client(api_key=settings.gemini_api_key)
        return self._client

    def _generate(self, contents, config):
        last = None
        for attempt in range(settings.gemini_max_retries):
            self.limiter.wait()
            try:
                self.calls += 1
                return self.client.models.generate_content(model=self.model, contents=contents, config=config)
            except Exception as exc:  # noqa: BLE001
                if not _retryable(exc):
                    raise
                last = exc
                time.sleep(5 * 2 ** attempt)
        raise RuntimeError(f"Gemini failed after {settings.gemini_max_retries} attempts: {last}")

    def plan(self, month: str, analysis: AnalysisResult) -> MonthPlan:
        from google.genai import types

        if self.search_fn is None:
            from ..rag.store import search
            self.search_fn = search

        ctx = AgentContext(month=month, analysis=analysis, search_fn=self.search_fn)
        result = MonthPlan(month=month)
        if len(ctx.candidates) < POSTS_PER_MONTH:
            result.status = "needs_review"
            result.warnings.append(
                f"only {len(ctx.candidates)} candidate photos, {POSTS_PER_MONTH} needed - upload more photos")
            result.posts = fallback_posts(ctx, result)
            return result

        tools = build_tools(ctx)
        by_name = {t.__name__: t for t in tools}
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT.format(month=month_label(month)),
            tools=tools,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.3,
        )
        contents: list[Any] = [types.Content(role="user", parts=[types.Part.from_text(
            text=f"Plan the Instagram feed for {month_label(month)}.")])]

        try:
            for step in range(1, MAX_STEPS + 1):
                resp = self._generate(contents, config)
                calls = getattr(resp, "function_calls", None) or []
                if not calls:
                    text = (getattr(resp, "text", "") or "").strip()
                    result.trace.append(AgentStep(step=step, tool="(answer)", summary=text[:300]))
                    if ctx.submitted:
                        break
                    contents.append(resp.candidates[0].content)
                    contents.append(types.Content(role="user", parts=[types.Part.from_text(
                        text="You have not submitted a plan yet. Call submit_plan.")]))
                    continue

                contents.append(resp.candidates[0].content)
                parts = []
                for fc in calls:
                    args = dict(fc.args or {})
                    fn = by_name.get(fc.name)
                    try:
                        output = fn(**args) if fn else {"error": f"unknown tool {fc.name}"}
                    except Exception as exc:  # noqa: BLE001 — bad arguments go back to the model
                        output = {"error": f"{type(exc).__name__}: {exc}"}
                    result.trace.append(AgentStep(step=step, tool=fc.name, args=_short(args),
                                                  summary=_summarise(output)))
                    parts.append(types.Part.from_function_response(name=fc.name, response={"result": output}))
                contents.append(types.Content(role="user", parts=parts))
                if ctx.submitted:
                    break
        except Exception as exc:  # noqa: BLE001
            log.exception("Planning agent failed")
            result.warnings.append(f"agent error: {type(exc).__name__}: {str(exc)[:200]}")

        result.model_calls = self.calls
        if ctx.submitted:
            result.posts = ctx.submitted
            result.content_gaps = ctx.content_gaps
            _, warnings = check_feed(ctx, [p.photo_id for p in result.posts])
            result.warnings += warnings
        else:
            result.warnings.append("the agent did not submit a valid plan - fallback plan used")
            result.posts = fallback_posts(ctx, result)

        if result.used_fallback or any(p.review_flags for p in result.posts) or result.warnings \
                or result.content_gaps:
            result.status = "needs_review"
        return result


# ------------------------------------------------------------------ fallback (no LLM)
def fallback_posts(ctx: AgentContext, result: MonthPlan) -> list[PlanPost]:
    """Greedy, rule-based plan: best score first, never the same category twice in a row."""
    result.used_fallback = True
    pool = sorted(ctx.candidates.values(), key=lambda p: -p.final_score)
    chosen = []
    while pool and len(chosen) < POSTS_PER_MONTH:
        prev = chosen[-1].vision.category if chosen else None
        pick = next((p for p in pool if p.vision.category != prev), pool[0])
        chosen.append(pick)
        pool.remove(pick)
    slots = posting_slots(ctx.month)
    return [PlanPost(order=i + 1, publish_at=slots[i].isoformat(), photo_id=p.photo_id, filename=p.filename,
                     category=p.vision.category.value, target_event="general brand content (fallback)",
                     rationale="Chosen by score and category rules (agent unavailable).",
                     sources=[SCHEDULE_SOURCE], review_flags=list(p.review_flags) + ["fallback plan - review"])
            for i, p in enumerate(chosen)]


def _short(args: dict) -> dict:
    return {k: (v if len(json.dumps(v, default=str)) < 200 else f"{str(v)[:200]}...") for k, v in args.items()}


def _summarise(output: Any) -> str:
    if isinstance(output, dict):
        if "error" in output:
            return f"ERROR {output['error']}"
        if "accepted" in output:
            return "accepted" if output["accepted"] else f"rejected: {output.get('errors')}"
        if "ok" in output:
            return "ok" if output["ok"] else f"errors: {output['errors']}"
        if "count" in output:
            return f"{output['count']} candidates"
        if "hits" in output:
            return f"{len(output['hits'])} hits: " + ", ".join(h["source"] for h in output["hits"])
        if "slots" in output:
            return f"{len(output['slots'])} slots"
        if "found" in output:
            return output.get("source") or output.get("message", "")
    return str(output)[:200]
