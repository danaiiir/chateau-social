"""Photo grounding: menu-specific words (ingredients, dishes, producers) may only appear in a
caption or a target event when the photo's own description shows them.

Example: a photo of seared fish must not be captioned "shaved black winter truffle", even though
truffle is on the menu and January is truffle season.
"""
from __future__ import annotations

import re
from functools import lru_cache

from ..config import settings

# words in the menu that say nothing specific about a photo
GENERIC = {
    "with", "from", "and", "the", "per", "person", "wine", "pairing", "menu", "tasting", "courses", "course",
    "dessert", "amuse", "bouche", "visual", "cues", "dark", "white", "green", "black", "pale", "yellow", "deep",
    "bright", "glossy", "golden", "thin", "round", "cream", "sauce", "jus", "oil", "drops", "slices", "seeds",
    "top", "glass", "glasses", "plate", "red", "pink", "orange", "crisp", "dots", "cylinder", "shell", "crushed",
    "ice", "fish", "meat", "seafood", "sparkling", "honey", "salt", "sea", "olive", "butter", "dark", "cocktails",
    "signature", "special", "occasion", "menus", "notes", "vegetarian", "version", "available", "request",
    "dishes", "listed", "here", "must", "named", "captions", "highlights", "pairs", "champagne", "celebrations",
    "festive", "details", "gala", "dinner", "live", "piano", "couple", "incl", "valid", "winter", "status",
    "demo", "data", "replace", "chateau", "real", "title", "source", "slow", "cooked", "line", "caught",
    # too generic for a caption claim, or event words handled by the events calendar
    "greek", "year", "christmas", "valentine", "brown", "roasted", "baked", "glazed", "poached", "aged",
    "translucent", "shaved", "shavings", "milk", "rock", "ruby",
}


@lru_cache(maxsize=1)
def signature_terms() -> tuple[str, ...]:
    """Distinctive menu words, e.g. truffle, celeriac, saffron, kozani, bergamot, halkidiki, tsipouro."""
    path = settings.knowledge_base_dir / "menu.md"
    if not path.exists():
        return ()
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^---.*?---", "", text, flags=re.S)           # front matter
    words = {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]{4,}", text)}
    return tuple(sorted(w for w in words if w not in GENERIC))


def _stem(word: str) -> str:
    return word[:-1] if word.endswith("s") else word


def ungrounded_terms(text: str, photo_text: str) -> list[str]:
    """Signature terms used in `text` that the photo description does not mention."""
    t, p = text.lower(), photo_text.lower()
    found = []
    for term in signature_terms():
        stem = _stem(term)[:6] if len(term) > 6 else _stem(term)
        if re.search(rf"\b{re.escape(stem)}", t) and not re.search(rf"\b{re.escape(stem)}", p):
            found.append(term)
    return found
