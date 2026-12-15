"""Step 6b — captions and monthly strategy, grounded in the knowledge base.

* The model only sees facts from the photo analysis, the plan and retrieved knowledge-base sections.
* Every caption/strategy lists the source labels it used; unknown labels are removed and flagged.
* Brand rules are checked in code (length, hashtags, banned words, emoji, dish names, caps).
  Failing captions get ONE automatic rewrite; anything still failing is flagged for human review.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Callable

from ..config import settings
from ..models import CaptionBatch, MonthPlan, PlanPost, Strategy, StrategyDraft
from ..rag.chunking import Chunk, load_chunks
from ..tools.vision import RateLimiter, _retryable, load_prompt_context
from .grounding import ungrounded_terms
from .schedule import month_label

log = logging.getLogger(__name__)
WRITER_PROMPT_VERSION = "w2"

REQUIRED_TAGS = ["#ChateauThessaloniki", "#FineDiningGreece"]
MAX_CAPTION_CHARS = 2200
MIN_TAGS, MAX_TAGS = 8, 15
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿\U0001F000-\U0001F2FF]")

# Brand sections every caption needs, fetched directly by label (always relevant)
BRAND_LABELS = [
    "brand_voice > Tone of voice", "brand_voice > Words we use", "brand_voice > Words we avoid",
    "brand_voice > Emoji policy", "brand_voice > Caption structure", "brand_voice > Rules",
    "instagram_guidelines > Caption rules", "instagram_guidelines > Hashtags",
]

CAPTION_PROMPT = """You write Instagram captions for CHATEAU, a fine-dining restaurant in Thessaloniki.

KNOWLEDGE (the ONLY facts you may use besides each post's FACTS; each block starts with its source label):
{knowledge}

POSTS:
{posts}

Write one caption per post, following the brand voice, caption structure and hashtag rules above.
Hard rules:
- Use only facts from the post's FACTS and the KNOWLEDGE. Never invent dishes, ingredients, prices,
  producers, events, dates or offers.
- Describe ONLY what the post's "photo shows" text says. Never name a menu dish or cocktail and never
  use menu ingredients, producers or regions (e.g. truffle, saffron, bergamot, Halkidiki, smoke) unless
  the "photo shows" text itself mentions them. Menu matches are not confirmed.
- Mention an event only if it is the post's target event; do not say "today" (posts go out days before).
- English, max one emoji (never in the first line), max one exclamation mark, no ALL-CAPS words.
- hashtags: {min_tags}-{max_tags} items, each starting with #, always including {required}.
  Choose the other tags for THIS post's subject (drink posts get drink/wine tags, interior posts
  atmosphere tags, event posts the event tag); do not give every post the same set.
- sources_used: the exact source labels (as written above) you relied on for this caption.
Return JSON only."""

STRATEGY_PROMPT = """You are the social media strategist for CHATEAU, a fine-dining restaurant in Thessaloniki.
Write the Instagram strategy summary for {month}.

KNOWLEDGE (the ONLY facts you may use; each block starts with its source label):
{knowledge}

THE PLANNED FEED:
{plan}

CONTENT GAPS (things the team still has to produce):
{gaps}

Return:
- summary: 3-4 sentences: the idea of the month and how the 8 posts support it.
- audiences: 2-3 personas, using the exact persona names from the knowledge, each with one sentence why.
- events: the events/occasions of the month this feed targets (only events from the knowledge).
- goals: 3 concrete goals for the month.
- kpis: 3-5 KPIs, taken from the KPI list in the knowledge.
- content_pillars: 3-4 short pillar names that describe the planned posts.
- sources_used: exact source labels you relied on.
Never invent events, numbers, offers or personas. If something is missing, say so in the summary.
Return JSON only."""


# ------------------------------------------------------------------ knowledge helpers
def chunks_by_label(kb_chunks: list[Chunk]) -> dict[str, Chunk]:
    return {c.label: c for c in kb_chunks}


def knowledge_block(chunks: list[Chunk]) -> str:
    seen, out = set(), []
    for c in chunks:
        if c.label in seen:
            continue
        seen.add(c.label)
        body = c.content.split("\n\n", 1)[-1].strip()          # drop the "Document/Section" header
        out.append(f"[{c.label}]\n{body}")
    return "\n\n".join(out)


def banned_terms(kb: dict[str, Chunk]) -> list[str]:
    chunk = kb.get("brand_voice > Words we avoid")
    if not chunk:
        return []
    text = chunk.content.split("\n\n", 1)[-1]
    terms = []
    for raw in text.replace("\n", ",").split(","):
        t = raw.strip().strip('"“”').strip()
        if not t or "caps" in t.lower() or "exclamation" in t.lower() or "(" in t:
            continue
        terms.append(t)
    return terms


def menu_names() -> list[str]:
    _, items = load_prompt_context()
    return [line[2:].split(":")[0].strip() for line in items.splitlines() if line.startswith("- ")]


# ------------------------------------------------------------------ caption checks (code, not prompt)
def normalise_tags(tags: list[str]) -> list[str]:
    out = []
    for t in list(tags) + REQUIRED_TAGS:
        t = "#" + re.sub(r"[^\w]", "", str(t).lstrip("#"), flags=re.UNICODE)
        if len(t) > 1 and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out


def check_caption(caption: str, tags: list[str], banned: list[str], dishes: list[str],
                  photo_text: str | None = None) -> list[str]:
    issues = []
    text = caption.strip()
    full = text + "\n\n" + " ".join(tags)
    if not text:
        return ["empty caption"]
    if len(full) > MAX_CAPTION_CHARS:
        issues.append(f"too long ({len(full)} > {MAX_CAPTION_CHARS} characters)")
    if not MIN_TAGS <= len(tags) <= MAX_TAGS:
        issues.append(f"{len(tags)} hashtags (need {MIN_TAGS}-{MAX_TAGS})")
    for term in banned:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.I):
            issues.append(f"banned word: '{term}'")
    emojis = EMOJI.findall(text)
    if len(emojis) > 1:
        issues.append(f"{len(emojis)} emojis (max 1)")
    lines = [l for l in text.splitlines() if l.strip()]
    # the "first line" is the hook: the first line, or the first sentence if the caption is one paragraph
    hook = lines[0] if len(lines) > 1 else re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    if EMOJI.search(hook):
        issues.append("emoji in the first line")
    if text.count("!") > 1:
        issues.append(f"{text.count('!')} exclamation marks (max 1)")
    caps = [w for w in re.findall(r"\b[A-Z]{4,}\b", text) if w != "CHATEAU"]
    if caps:
        issues.append(f"all-caps words: {caps[:3]}")
    named = [d for d in dishes if d.lower() in text.lower()]
    if named:
        issues.append(f"names an unconfirmed menu item: {named}")
    if "#" in text:
        issues.append("hashtags inside the caption text (put them in the hashtag list)")
    if photo_text is not None:
        claims = ungrounded_terms(text, photo_text)
        if claims:
            issues.append(f"mentions {claims} but the photo does not show it (photo: {photo_text[:80]})")
    return issues


# ------------------------------------------------------------------ writer
class ContentWriter:
    def __init__(self, client: Any = None, model: str | None = None, search_fn: Callable | None = None):
        self._client = client
        self.model = model or settings.gemini_model
        self.search_fn = search_fn
        self.limiter = RateLimiter(settings.gemini_rpm)
        self.calls = 0
        self.kb = chunks_by_label(load_chunks(settings.knowledge_base_dir))
        self.banned = banned_terms(self.kb)
        self.dishes = menu_names()

    @property
    def client(self):
        if self._client is None:
            if not settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not set in .env")
            from google import genai
            self._client = genai.Client(api_key=settings.gemini_api_key)
        return self._client

    def _json_call(self, prompt: str, schema):
        from google.genai import types

        config = types.GenerateContentConfig(response_mime_type="application/json",
                                             response_schema=schema, temperature=0.6)
        last = None
        for attempt in range(settings.gemini_max_retries):
            self.limiter.wait()
            try:
                self.calls += 1
                resp = self.client.models.generate_content(model=self.model, contents=prompt, config=config)
                parsed = getattr(resp, "parsed", None)
                if isinstance(parsed, schema):
                    return parsed
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (getattr(resp, "text", "") or "").strip())
                return schema.model_validate(json.loads(text))
            except (ValueError, json.JSONDecodeError) as exc:     # bad JSON -> try again
                last = exc
            except Exception as exc:  # noqa: BLE001
                if not _retryable(exc):
                    raise
                last = exc
                time.sleep(5 * 2 ** attempt)
        raise RuntimeError(f"Gemini failed after {settings.gemini_max_retries} attempts: {last}")

    # ---------------------------------------------------------------- captions
    def _post_knowledge(self, post: PlanPost) -> list[Chunk]:
        """RAG per post: the target event + plan note, searched in events and personas.
        Menu sections are NOT given to the caption writer: menu matches are unconfirmed and v1 copied
        menu ingredients into captions of photos that did not show them."""
        chunks = [self.kb[s] for s in post.sources if s in self.kb and s.startswith("events_calendar")]
        if self.search_fn:
            try:
                res = self.search_fn(f"{post.target_event}. {post.rationale}", k=2,
                                     sources=["events_calendar", "personas"])
                chunks += [self.kb[f"{h.source_id} > {h.section}"] for h in res.hits
                           if f"{h.source_id} > {h.section}" in self.kb]
            except Exception as exc:  # noqa: BLE001 — captions can still be written from brand rules
                log.warning("Caption search failed: %s", exc)
        return chunks

    def _posts_block(self, posts: list[PlanPost], descriptions: dict[str, str],
                     knowledge: dict[int, list[Chunk]], feedback: dict[int, list[str]]) -> str:
        lines = []
        for p in posts:
            when = datetime.fromisoformat(p.publish_at).strftime("%A %d %B %Y, %H:%M")
            lines.append(f"Post {p.order}:\n  FACTS: publishes {when}; category {p.category}; "
                         f"photo shows: {descriptions.get(p.photo_id, '')}; target: {p.target_event}; "
                         f"plan note: {p.rationale}\n  RELEVANT SOURCES: "
                         + ", ".join(c.label for c in knowledge[p.order]))
            if feedback.get(p.order):
                lines.append(f"  YOUR PREVIOUS CAPTION FAILED THESE CHECKS, FIX THEM: {feedback[p.order]}")
        return "\n".join(lines)

    def write_captions(self, plan: MonthPlan, descriptions: dict[str, str]) -> list[str]:
        """Fills caption fields on plan.posts in place. Returns errors (empty if all went well)."""
        knowledge = {p.order: self._post_knowledge(p) for p in plan.posts}
        all_chunks = [self.kb[l] for l in BRAND_LABELS if l in self.kb] + \
                     [c for p in plan.posts for c in knowledge[p.order]]
        allowed = {c.label for c in all_chunks}
        block = knowledge_block(all_chunks)

        todo, feedback, errors = list(plan.posts), {}, []
        for attempt in range(2):                     # first draft + one rewrite of failing captions
            prompt = CAPTION_PROMPT.format(knowledge=block, posts=self._posts_block(todo, descriptions, knowledge, feedback),
                                           min_tags=MIN_TAGS, max_tags=MAX_TAGS, required=" ".join(REQUIRED_TAGS))
            try:
                batch: CaptionBatch = self._json_call(prompt, CaptionBatch)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"caption writer failed: {exc}")
                break
            drafts = {d.order: d for d in batch.items}
            failed = []
            for post in todo:
                d = drafts.get(post.order)
                if d is None:
                    post.caption_issues = ["no caption returned"]
                    failed.append(post)
                    continue
                post.caption = d.caption.strip()
                post.hashtags = normalise_tags(d.hashtags)
                post.caption_sources = [s for s in d.sources_used if s in allowed]
                unknown = [s for s in d.sources_used if s not in allowed]
                post.caption_issues = check_caption(post.caption, post.hashtags, self.banned, self.dishes,
                                                    photo_text=descriptions.get(post.photo_id, ""))
                if unknown:
                    post.caption_issues.append(f"cited unknown sources (removed): {unknown}")
                if not post.caption_sources:
                    post.caption_issues.append("no knowledge-base source cited")
                if post.caption_issues:
                    failed.append(post)
            if not failed:
                break
            feedback = {p.order: p.caption_issues for p in failed}
            todo = failed

        for post in plan.posts:
            if post.caption_issues:
                post.review_flags.append("caption failed brand checks: " + "; ".join(post.caption_issues))
        return errors

    # ---------------------------------------------------------------- strategy
    def write_strategy(self, plan: MonthPlan) -> Strategy:
        month = month_label(plan.month)
        labels = [f"events_calendar > {month}", "instagram_guidelines > KPIs to track monthly",
                  "instagram_guidelines > Grid (feed) rules", "brand_voice > Who we are"] + \
                 [l for l in self.kb if l.startswith("personas > ")]
        chunks = [self.kb[l] for l in labels if l in self.kb]
        allowed = {c.label for c in chunks}
        personas = {l.split(" > ", 1)[1].lstrip("0123456789. ").strip() for l in allowed if l.startswith("personas")}

        plan_lines = "\n".join(
            f"- {datetime.fromisoformat(p.publish_at):%a %d %b}: {p.category} - {p.target_event} - {p.rationale}"
            for p in plan.posts)
        gaps = "\n".join(f"- {g}" for g in plan.content_gaps) or "- none"
        draft: StrategyDraft = self._json_call(
            STRATEGY_PROMPT.format(month=month, knowledge=knowledge_block(chunks), plan=plan_lines, gaps=gaps),
            StrategyDraft)

        strat = Strategy(month=plan.month, **draft.model_dump())
        prompt_parts = {"THE PLANNED FEED", "CONTENT GAPS", "KNOWLEDGE"}      # inputs, not KB sources
        unknown = [s for s in strat.sources_used if s not in allowed and s.strip().upper() not in prompt_parts]
        strat.sources_used = [s for s in strat.sources_used if s in allowed]
        if unknown:
            strat.issues.append(f"cited unknown sources (removed): {unknown}")
        bad = [a.persona for a in strat.audiences
               if not any(p.lower() in a.persona.lower() or a.persona.lower() in p.lower() for p in personas)]
        if bad:
            strat.issues.append(f"unknown personas (removed): {bad}")
            strat.audiences = [a for a in strat.audiences if a.persona not in bad]
        strat.todo = list(plan.content_gaps) + [
            f"Post {p.order} ({datetime.fromisoformat(p.publish_at):%d %b}): {f}"
            for p in plan.posts for f in p.review_flags]
        return strat
