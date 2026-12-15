"""Step 6b: caption checks, caption rewrite loop, strategy validation, full pipeline (all with fake Gemini)."""
import json
import re
import types

from app.agent.planner import PlanningAgent
from app.agent.writer import ContentWriter, check_caption, normalise_tags
from app.models import MonthPlan, PlanPost
from app.pipeline import run_pipeline
from test_planner import GOOD, ScriptedClient, analysis, fake_search, submit

BANNED = ["cheap", "deal", "epic", "OMG"]
DISHES = ["Sea Bass Crudo", "Lamb with Kozani Saffron"]
TAGS = normalise_tags(["#FineDining", "#TastingMenu", "#Thessaloniki", "#WinterMenu", "#GreekWine", "#ChefsTable"])
GOOD_CAPTION = "Candlelight and crisp linen.\n\nA slow winter evening at our table.\n\nReserve your table, link in bio. 🍷"


# ------------------------------------------------------------------ checks
def test_required_tags_always_added_and_normalised():
    tags = normalise_tags(["fine dining", "#Greek Wine", "#greekwine"])
    assert tags[:2] == ["#finedining", "#GreekWine"] and "#ChateauThessaloniki" in tags and len(tags) == 4


def test_good_caption_passes():
    assert check_caption(GOOD_CAPTION, TAGS, BANNED, DISHES) == []


def test_brand_violations_detected():
    issues = " | ".join(check_caption("🍷 EPIC night! Our Sea Bass Crudo is a great deal!! #yum", TAGS[:3], BANNED, DISHES))
    for expected in ["hashtags (need", "'deal'", "'epic'", "emoji in the first line", "exclamation",
                     "all-caps", "unconfirmed menu item", "hashtags inside"]:
        assert expected in issues, expected


def test_word_boundaries():
    assert check_caption("An ideal evening.", TAGS, BANNED, DISHES) == []     # "ideal" is not "deal"


# ------------------------------------------------------------------ fake Gemini for the writer
class WriterClient:
    """First caption draft breaks the rules for post 1; the rewrite fixes it. Strategy cites a fake persona."""

    def __init__(self, always_bad=False):
        self.models, self.calls, self.always_bad = self, [], always_bad

    def generate_content(self, model, contents, config):
        self.calls.append(contents)
        if "Write one caption per post" in contents:
            orders = [int(n) for n in re.findall(r"^Post (\d+):", contents, re.M)]
            first = len([c for c in self.calls if "Write one caption per post" in c]) == 1
            items = []
            for o in orders:
                bad = o == 1 and (first or self.always_bad)
                items.append({"order": o,
                              "caption": "A cheap deal!!" if bad else GOOD_CAPTION,
                              "hashtags": ["#FineDining", "#TastingMenu", "#Thessaloniki", "#WinterMenu",
                                           "#GreekWine", "#ChefsTable"],
                              "sources_used": ["brand_voice > Tone of voice"]})
            return types.SimpleNamespace(parsed=None, text=json.dumps({"items": items}))
        return types.SimpleNamespace(parsed=None, text=json.dumps({
            "summary": "January is about slow winter evenings.",
            "audiences": [{"persona": "The Celebrating Couple", "why": "intimate dinners"},
                          {"persona": "Crypto Millionaires", "why": "invented"}],
            "events": ["Vasilopita season"], "goals": ["g1", "g2", "g3"],
            "kpis": ["Saves and shares"], "content_pillars": ["Plates", "Atmosphere", "People"],
            "sources_used": ["events_calendar > January 2027", "tripadvisor > reviews"]}))


def plan_with_posts():
    posts = [PlanPost(order=i + 1, publish_at=f"2027-01-{5 + i:02d}T19:00:00", photo_id=pid, filename=f"{pid}.jpg",
                      category="dish", target_event="Vasilopita season", rationale="fits",
                      sources=["events_calendar > January 2027"]) for i, pid in enumerate(GOOD)]
    return MonthPlan(month="2027-01", posts=posts, content_gaps=["No truffle photo"])


def test_bad_caption_is_rewritten_once(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    client = WriterClient()
    plan = plan_with_posts()
    errors = ContentWriter(client=client, search_fn=fake_search).write_captions(plan, {})
    assert not errors and len(client.calls) == 2
    assert "Post 1:" in client.calls[1] and "Post 2:" not in client.calls[1]   # only the failing post is redone
    assert all(p.caption == GOOD_CAPTION and not p.caption_issues for p in plan.posts)


def test_caption_still_bad_after_rewrite_is_flagged(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    plan = plan_with_posts()
    ContentWriter(client=WriterClient(always_bad=True), search_fn=fake_search).write_captions(plan, {})
    assert any("caption failed brand checks" in f for f in plan.posts[0].review_flags)
    assert not plan.posts[1].review_flags


def test_strategy_removes_invented_persona_and_source(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    s = ContentWriter(client=WriterClient(), search_fn=fake_search).write_strategy(plan_with_posts())
    assert [a.persona for a in s.audiences] == ["The Celebrating Couple"]
    assert s.sources_used == ["events_calendar > January 2027"]
    assert any("Crypto" in i for i in s.issues) and any("tripadvisor" in i for i in s.issues)
    assert s.todo[0] == "No truffle photo"


# ------------------------------------------------------------------ end to end
def test_full_pipeline(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    monkeypatch.setattr("app.pipeline.run_analysis", lambda paths, **kw: analysis())
    agent = PlanningAgent(client=ScriptedClient([[("get_events_for_month", {})],
                                                [submit(GOOD, ["events_calendar > January 2027"])]]),
                          search_fn=fake_search)
    writer = ContentWriter(client=WriterClient(), search_fn=fake_search)
    run = run_pipeline([tmp_path / "x.jpg"], "2027-01", run_id="test", agent=agent, writer=writer, save=False)
    assert len(run.plan.posts) == 8 and all(p.caption for p in run.plan.posts)
    assert run.strategy is not None and run.status == "needs_review"      # gaps + strategy issues -> human review
    assert run.model_calls == 2 + 3                                        # 2 agent + 2 caption + 1 strategy


# ------------------------------------------------------------------ photo grounding (w2)
def test_caption_claiming_ingredients_not_in_photo_is_flagged():
    fish = "A seared salmon fillet with vegetable salsa in a white bowl."
    truffle = "A golden round of salt-baked celeriac meets shaved black winter truffle.\n\nReserve your table."
    issues = check_caption(truffle, TAGS, BANNED, DISHES, photo_text=fish)
    assert any("truffle" in i and "photo does not show" in i for i in issues)
    menu_copy = "Translucent slices. Line-caught sea bass, bergamot and olive oil from Halkidiki."
    issues = check_caption(menu_copy, TAGS, BANNED, DISHES, photo_text="A plated seafood dish with greens")
    assert any("bergamot" in i and "halkidiki" in i for i in issues)
    assert check_caption(GOOD_CAPTION, TAGS, BANNED, DISHES, photo_text="Restaurant interior") == []


def test_writer_is_not_given_menu_sections(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    seen = {}

    def spy_search(query, sources=None, **kw):
        seen["sources"] = sources
        return fake_search(query, sources=sources)
    client = WriterClient()
    ContentWriter(client=client, search_fn=spy_search).write_captions(plan_with_posts(), {})
    assert "menu" not in seen["sources"]
    assert "[menu >" not in client.calls[0]


def test_emoji_at_end_of_one_paragraph_caption_is_allowed():
    one_paragraph = "Warm light falls across the bar. Step into a quiet evening. Reserve your table. 🍷"
    assert check_caption(one_paragraph, TAGS, BANNED, DISHES) == []
    assert any("first line" in i for i in check_caption("🍷 Warm light falls across the bar. Reserve.", TAGS, BANNED, DISHES))


def test_photos_approved_in_earlier_plans_are_not_reused(monkeypatch, tmp_path):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    data = analysis(n=10)
    for i, p in enumerate(data.photos):
        p.quality.sha256 = f"hash{i + 1:02d}"
    monkeypatch.setattr("app.pipeline.run_analysis", lambda paths, **kw: data)
    used = {"hash01": "2027-01 plan, post 1", "hash02": "2027-01 plan, post 2"}
    agent = PlanningAgent(client=ScriptedClient([[("get_events_for_month", {})],
                                                [submit(GOOD, ["events_calendar > January 2027"])],
                                                [submit(["p03", "p04", "p05", "p06", "p07", "p08", "p09", "p10"],
                                                        ["events_calendar > January 2027"])]]),
                          search_fn=fake_search)
    writer = ContentWriter(client=WriterClient(), search_fn=fake_search)
    run = run_pipeline([tmp_path / "x.jpg"], "2027-02", run_id="t2", agent=agent, writer=writer,
                       save=False, used_photos=used)
    by_id = {p.photo_id: p for p in run.analysis.photos}
    assert by_id["p01"].status == "rejected" and "already approved in the 2027-01 plan" in by_id["p01"].reject_reason
    assert run.analysis.candidates == 8
    assert {"p01", "p02"}.isdisjoint(p.photo_id for p in run.plan.posts)   # first submit (with p01) was rejected
