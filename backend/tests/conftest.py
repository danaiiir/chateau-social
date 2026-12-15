import sys
import types as _types
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# If google-genai is not installed (e.g. CI without network), provide a tiny stand-in so the
# vision code can be tested with a fake client. With google-genai installed, the real one is used.
try:
    from google.genai import types as _genai_types  # noqa: F401
except ImportError:
    genai_types = _types.SimpleNamespace(
        Part=_types.SimpleNamespace(
            from_bytes=lambda data, mime_type: ("image", mime_type, len(data)),
            from_text=lambda text: ("text", text),
            from_function_response=lambda name, response: ("function_response", name, response),
        ),
        Content=lambda role, parts: (role, parts),
        GenerateContentConfig=lambda **kw: kw,
        AutomaticFunctionCallingConfig=lambda **kw: kw,
        EmbedContentConfig=lambda **kw: kw,
    )
    google = sys.modules.setdefault("google", _types.ModuleType("google"))
    genai = _types.ModuleType("google.genai")
    genai.types = genai_types
    google.genai = genai
    sys.modules["google.genai"] = genai
    sys.modules["google.genai.types"] = genai_types


def textured(h=1200, w=1600, seed=0, base=110, amp=60):
    """A sharp 'photo-like' image: smooth gradient + fine detail."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    # the seed changes the large-scale structure too, so different seeds are not duplicates
    img = base + 30 * np.sin((x + seed * 211) / (60.0 + seed * 17)) + 30 * np.cos((y - seed * 97) / (50.0 + seed * 23))
    img = img[..., None] + rng.normal(0, amp / 3, (h, w, 3))
    cv2.rectangle(img, (400, 300), (1100, 900), (200, 180, 160), 6)
    return np.clip(img, 0, 255).astype(np.uint8)


@pytest.fixture
def make_jpg(tmp_path):
    def _make(name, img):
        p = tmp_path / name
        cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        return p
    return _make
