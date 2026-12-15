"""Tool 2 — Gemini vision: structured description + aesthetic and brand-fit scores.

Free-tier friendly:
* several photos per request (VISION_BATCH_SIZE, default 5)
* photos are downscaled to 768 px JPEG before sending (fewer tokens)
* results cached on disk by file hash + model + prompt version (re-runs cost nothing)
* simple rate limiter (GEMINI_RPM) + retries with backoff on 429 / 5xx
"""
from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageOps

from ..config import settings
from ..models import PhotoCategory, VisionBatch, VisionItem

log = logging.getLogger(__name__)

PROMPT_VERSION = "v2"   # bump when the prompt changes -> cache is refreshed; log changes in eval/prompt_log.md
SEND_LONG_SIDE = 768

PROMPT_TEMPLATE = """You are the photo editor for CHATEAU, a fine-dining restaurant (modern Greek cuisine, French technique).
You review photos for the restaurant's Instagram feed.

BRAND VISUAL GUIDE (source: brand_voice):
{visual_guide}

CURRENT MENU ITEMS (source: menu) — name: visual cues:
{menu_items}

For EACH photo (identified by the photo_id text before it) return one item with:
- photo_id: exactly as given
- is_restaurant_content: true only if it shows food, drinks, a restaurant interior, table, kitchen, chef or guests dining
- category: one of {categories}
- description: one factual sentence of what is visible
- dish_guess: the food/drink in plain generic words (e.g. "seared fish with greens"), or null. Never use menu names here.
- menu_match: an EXACT menu item name ONLY if ALL of its visual cues are clearly visible; otherwise null.
  Most photos match NO menu item - null is the correct answer whenever you are not sure.
- menu_match_evidence: if menu_match is set, the visual cues you actually see that prove it; otherwise []
- aesthetic_score: 1-10 (composition, lighting, focus on subject, appetite appeal, Instagram-worthiness)
- brand_fit: 1-10 (how well it matches Chateau's fine-dining visual guide; fast food, takeaway,
  bright casual cafe style, crowded casual scenes and non-restaurant photos score low)
- mood: 2-4 words
- dominant_colors: up to 4 simple colour names
- issues: short list of visual problems (e.g. "cluttered background", "flash glare"); empty list if none
- confidence: 0-1, how sure you are about category and dish

Be strict and consistent: a 9-10 is portfolio quality. Return JSON only."""


# ------------------------------------------------------------------ knowledge used in the prompt
def _section(text: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def load_prompt_context(kb_dir: Path | None = None) -> tuple[str, str]:
    kb_dir = kb_dir or settings.knowledge_base_dir
    brand = (kb_dir / "brand_voice.md").read_text(encoding="utf-8") if (kb_dir / "brand_voice.md").exists() else ""
    menu = (kb_dir / "menu.md").read_text(encoding="utf-8") if (kb_dir / "menu.md").exists() else ""

    visual = _section(brand, "Visual identity") or "Dark, moody, elegant fine-dining photography."
    items = []
    # "### 3. Sea Bass Crudo" ... "Visual cues: ..."
    for name, body in re.findall(r"^###\s+(?:\d+\.\s*)?(?:[^:\n]*:\s*)?(.+?)\n(.*?)(?=^##|\Z)", menu, re.S | re.M):
        cues = re.search(r"Visual cues:\s*(.+)", body)
        items.append(f"- {name.strip()}: {cues.group(1).strip() if cues else body.strip().splitlines()[0]}")
    # signature cocktails: "- **Mastiha Spritz** — ... (cues)"
    for name, rest in re.findall(r"^- \*\*(.+?)\*\*\s*[—-]\s*(.+)$", menu, re.M):
        items.append(f"- {name.strip()}: {rest.strip()}")
    return visual, "\n".join(items) or "(menu not available)"


# ------------------------------------------------------------------ cache
class VisionCache:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        if path.exists():
            try:
                self._data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                log.warning("Vision cache corrupted, starting empty")

    @staticmethod
    def key(sha256: str, model: str) -> str:
        return f"{sha256}:{model}:{PROMPT_VERSION}"

    def get(self, key: str) -> Optional[dict]:
        return self._data.get(key)

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ rate limiter
class RateLimiter:
    def __init__(self, rpm: int):
        self.interval = 60.0 / max(rpm, 1) + 0.5
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


def _retryable(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code == 429 or code >= 500
    return isinstance(exc, (TimeoutError, ConnectionError))


def image_bytes_for_model(path: Path) -> bytes:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((SEND_LONG_SIDE, SEND_LONG_SIDE), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _clamp(v: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return lo


def normalise(item: VisionItem, menu_names: set[str]) -> VisionItem:
    item.aesthetic_score = round(_clamp(item.aesthetic_score, 1, 10), 1)
    item.brand_fit = round(_clamp(item.brand_fit, 1, 10), 1)
    item.confidence = round(_clamp(item.confidence, 0, 1), 2)
    # menu_match must be a real menu item, never an invention
    if item.menu_match and item.menu_match.strip().lower() not in menu_names:
        item.issues.append(f"model suggested unknown menu item '{item.menu_match}' (removed)")
        item.menu_match = None
    if item.menu_match and not item.menu_match_evidence:
        item.issues.append(f"menu match '{item.menu_match}' had no visual evidence (removed)")
        item.menu_match = None
    return item


# ------------------------------------------------------------------ analyzer
class VisionAnalyzer:
    def __init__(self, client: Any = None, model: str | None = None, kb_dir: Path | None = None,
                 cache: VisionCache | None = None, rpm: int | None = None):
        self.model = model or settings.gemini_model
        self._client = client
        self.cache = cache or VisionCache(settings.cache_dir / "vision_cache.json")
        self.limiter = RateLimiter(rpm or settings.gemini_rpm)
        visual, menu_items = load_prompt_context(kb_dir)
        self.prompt = PROMPT_TEMPLATE.format(
            visual_guide=visual, menu_items=menu_items,
            categories=", ".join(c.value for c in PhotoCategory),
        )
        self.menu_names = {line[2:].split(":")[0].strip().lower() for line in menu_items.splitlines()
                           if line.startswith("- ")}
        self.calls = 0
        self.cache_hits = 0

    @property
    def client(self):
        if self._client is None:
            if not settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not set in .env")
            from google import genai
            self._client = genai.Client(api_key=settings.gemini_api_key)
        return self._client

    def analyze(self, photos: list[tuple[str, Path, str]]) -> tuple[dict[str, VisionItem], list[str]]:
        """photos: list of (photo_id, path, sha256). Returns ({photo_id: VisionItem}, errors)."""
        results: dict[str, VisionItem] = {}
        errors: list[str] = []
        todo = []
        for pid, path, sha in photos:
            cached = self.cache.get(VisionCache.key(sha, self.model))
            if cached:
                results[pid] = VisionItem.model_validate({**cached, "photo_id": pid})
                self.cache_hits += 1
            else:
                todo.append((pid, path, sha))

        size = max(1, settings.vision_batch_size)
        for start in range(0, len(todo), size):
            batch = todo[start:start + size]
            try:
                items = self._call_batch(batch)
            except Exception as exc:  # noqa: BLE001 — one failed batch must not kill the run
                ids = ", ".join(p for p, _, _ in batch)
                errors.append(f"vision failed for {ids}: {type(exc).__name__}: {str(exc)[:200]}")
                log.exception("Vision batch failed")
                continue
            by_id = {i.photo_id: i for i in items}
            for pid, _path, sha in batch:
                item = by_id.get(pid)
                if item is None:
                    errors.append(f"vision returned no result for {pid}")
                    continue
                item = normalise(item, self.menu_names)
                results[pid] = item
                self.cache.put(VisionCache.key(sha, self.model), item.model_dump(mode="json"))
        return results, errors

    def _call_batch(self, batch: list[tuple[str, Path, str]]) -> list[VisionItem]:
        from google.genai import types

        contents: list[Any] = [self.prompt]
        for pid, path, _sha in batch:
            contents.append(f"photo_id: {pid}")
            contents.append(types.Part.from_bytes(data=image_bytes_for_model(path), mime_type="image/jpeg"))
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=VisionBatch,
            temperature=0.2,
        )

        last_exc: Exception | None = None
        for attempt in range(settings.gemini_max_retries):
            self.limiter.wait()
            try:
                self.calls += 1
                resp = self.client.models.generate_content(model=self.model, contents=contents, config=config)
                return parse_response(resp)
            except ValueError as exc:            # bad / non-JSON answer -> retry once more
                last_exc = exc
                log.warning("Unparseable vision answer (attempt %d): %s", attempt + 1, exc)
            except Exception as exc:  # noqa: BLE001
                if not _retryable(exc):
                    raise
                last_exc = exc
                wait = 5 * 2 ** attempt
                log.warning("Gemini error %s, retrying in %ss", getattr(exc, "code", exc), wait)
                time.sleep(wait)
        raise RuntimeError(f"gave up after {settings.gemini_max_retries} attempts: {last_exc}")


def parse_response(resp: Any) -> list[VisionItem]:
    parsed = getattr(resp, "parsed", None)
    if isinstance(parsed, VisionBatch):
        return parsed.items
    text = getattr(resp, "text", None) or ""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not JSON: {text[:120]!r}") from exc
    if isinstance(data, list):
        data = {"items": data}
    try:
        return VisionBatch.model_validate(data).items
    except Exception as exc:  # pydantic ValidationError
        raise ValueError(f"schema mismatch: {exc}") from exc
