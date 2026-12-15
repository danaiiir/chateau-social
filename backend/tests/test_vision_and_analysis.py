"""Vision parsing, safety rules and the combined decision logic — with a fake Gemini client."""
import json
import types

import pytest

from app.models import VisionItem
from app.tools.analysis import run_analysis
from app.tools.vision import VisionAnalyzer, VisionCache, normalise, parse_response
from conftest import textured


def item(pid, **kw):
    base = dict(photo_id=pid, is_restaurant_content=True, category="dish", description="plated lamb",
                dish_guess="lamb", menu_match="Lamb with Kozani Saffron", aesthetic_score=8, brand_fit=8,
                mood="dark, elegant", dominant_colors=["black", "gold"], issues=[], confidence=0.9)
    base.update(kw)
    return base


class FakeClient:
    """Mimics client.models.generate_content and returns canned JSON per photo_id."""

    def __init__(self, answers, fail_times=0, error_code=429):
        self.answers, self.fail_times, self.error_code, self.calls = answers, fail_times, error_code, 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        if self.fail_times:
            self.fail_times -= 1
            err = Exception("quota")
            err.code = self.error_code
            raise err
        ids = [c.split(": ")[1] for c in contents if isinstance(c, str) and c.startswith("photo_id: ")]
        return types.SimpleNamespace(parsed=None, text=json.dumps({"items": [self.answers[i] for i in ids]}))


@pytest.fixture
def analyzer_factory(tmp_path):
    def _make(client):
        return VisionAnalyzer(client=client, model="fake", cache=VisionCache(tmp_path / "cache.json"), rpm=6000)
    return _make


# ------------------------------------------------------------------ parsing & normalisation
def test_parse_code_fenced_json():
    resp = types.SimpleNamespace(parsed=None, text="```json\n" + json.dumps([item("p01")]) + "\n```")
    assert parse_response(resp)[0].photo_id == "p01"


def test_parse_garbage_raises_value_error():
    with pytest.raises(ValueError):
        parse_response(types.SimpleNamespace(parsed=None, text="Sorry, I cannot help"))


def test_normalise_clamps_and_blocks_invented_menu_items():
    v = VisionItem.model_validate(item("p01", aesthetic_score=14, confidence=1.7, menu_match="Truffle Pizza"))
    v = normalise(v, {"lamb with kozani saffron"})
    assert v.aesthetic_score == 10 and v.confidence == 1
    assert v.menu_match is None and "unknown menu item" in v.issues[-1]


# ------------------------------------------------------------------ analyzer behaviour
def test_batching_cache_and_retry(make_jpg, analyzer_factory, monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    paths = [make_jpg(f"{i}.jpg", textured(seed=i)) for i in range(7)]
    answers = {f"p{i + 1:02d}": item(f"p{i + 1:02d}") for i in range(7)}
    client = FakeClient(answers, fail_times=1)               # first call gets a 429
    res = run_analysis(paths, analyzer=analyzer_factory(client))
    assert res.candidates == 7 and not res.errors
    assert client.calls == 3                                 # 1 failed + 2 batches (5 + 2)

    client2 = FakeClient(answers)
    res2 = run_analysis(paths, analyzer=analyzer_factory(client2))
    assert client2.calls == 0 and res2.cache_hits == 7       # second run: all from cache


def test_decisions(make_jpg, analyzer_factory):
    paths = [make_jpg(f"{i}.jpg", textured(seed=i)) for i in range(4)]
    answers = {
        "p01": item("p01"),
        "p02": item("p02", brand_fit=2, description="burger and fries"),
        "p03": item("p03", is_restaurant_content=False, category="other", description="mountain road"),
        "p04": item("p04", category="dessert", menu_match=None, confidence=0.4),
    }
    res = run_analysis(paths, analyzer=analyzer_factory(FakeClient(answers)))
    by = {p.photo_id: p for p in res.photos}
    assert by["p01"].status == "candidate"
    assert by["p02"].status == "rejected" and "off-brand" in by["p02"].reject_reason
    assert by["p03"].status == "rejected" and "not restaurant" in by["p03"].reject_reason
    assert by["p04"].status == "candidate"
    assert any("not found on the menu" in f for f in by["p04"].review_flags)
    assert any("low confidence" in f for f in by["p04"].review_flags)
    assert res.status == "needs_review"                      # only 2 candidates < 8 posts


def test_api_failure_gives_failed_status(make_jpg, analyzer_factory, monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    paths = [make_jpg(f"{i}.jpg", textured(seed=i)) for i in range(3)]
    client = FakeClient({}, fail_times=99, error_code=503)
    res = run_analysis(paths, analyzer=analyzer_factory(client))
    assert res.status == "failed" and res.errors
    assert all(p.status == "review" for p in res.photos)
