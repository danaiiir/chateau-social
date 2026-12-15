"""Step 6a: posting slots, feed rules, the agent loop (fake Gemini) and the fallback."""
import types

import pytest

from app.agent.planner import PlanningAgent
from app.agent.schedule import posting_slots
from app.agent.tools import AgentContext, check_feed
from app.models import AnalysisResult, KBHit, KBSearchResult, PhotoAnalysis, QualityReport, VisionItem

CATS = ["dish", "interior", "drink", "chef_kitchen", "dish", "guests_dining",
        "table_setting", "dessert", "interior", "dish"]


def analysis(n=10):
    photos = []
    for i in range(n):
        pid = f"p{i + 1:02d}"
        v = VisionItem(photo_id=pid, is_restaurant_content=True, category=CATS[i % len(CATS)],
                       description=f"photo {pid}", aesthetic_score=8, brand_fit=8, mood="moody",
                       dominant_colors=[], issues=[], confidence=0.9)
        photos.append(PhotoAnalysis(photo_id=pid, filename=f"{pid}.jpg", status="candidate",
                                    final_score=90 - i, vision=v,
                                    quality=QualityReport(photo_id=pid, filename=f"{pid}.jpg", passed=True)))
    return AnalysisResult(run_id="t", total=n, passed_quality=n, sent_to_vision=n, candidates=n,
                          vision_calls=0, cache_hits=0, photos=photos)


def fake_search(query, sources=None, **kw):
    hit = KBHit(source_id="personas", section="1. The Celebrating Couple", content="couples...", score=0.7)
    return KBSearchResult(query=query, found=True, hits=[hit], message="1 found", best_score=0.7)


GOOD = ["p01", "p02", "p03", "p04", "p05", "p06", "p07", "p08"]


def test_january_2027_slots():
    s = [d.strftime("%a %d %H:%M") for d in posting_slots("2027-01")]
    assert s == ["Tue 05 19:00", "Fri 08 13:00", "Tue 12 19:00", "Fri 15 13:00",
                 "Tue 19 19:00", "Fri 22 13:00", "Tue 26 19:00", "Fri 29 13:00"]


def test_bad_month_rejected():
    with pytest.raises(ValueError):
        posting_slots("January")


def test_feed_rules():
    ctx = AgentContext(month="2027-01", analysis=analysis())
    assert check_feed(ctx, GOOD)[0] == []
    errors, _ = check_feed(ctx, ["p01", "p05"] + GOOD[2:])           # dish, dish adjacent + duplicate p05
    assert any("both 'dish'" in e for e in errors) or any("twice" in e for e in errors)
    errors, _ = check_feed(ctx, GOOD[:7] + ["p99"])
    assert any("not candidate" in e for e in errors)


class ScriptedClient:
    """Returns pre-scripted function calls, like Gemini would."""

    def __init__(self, script):
        self.script, self.models = list(script), self

    def generate_content(self, model, contents, config):
        calls = self.script.pop(0)
        fcs = [types.SimpleNamespace(name=n, args=a) for n, a in calls]
        return types.SimpleNamespace(function_calls=fcs, text="done" if not fcs else None,
                                     candidates=[types.SimpleNamespace(content=("model", calls))])


def submit(ids, sources, gaps=()):
    return ("submit_plan", {"photo_ids": ids, "target_events": ["Vasilopita season"] * 8,
                            "rationales": ["fits"] * 8, "sources": sources, "content_gaps": list(gaps)})


def test_agent_happy_path(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    script = [
        [("get_events_for_month", {}), ("search_knowledge_base", {"query": "audience", "source": "personas"})],
        [("get_photo_candidates", {}), ("get_posting_slots", {})],
        [("check_feed_plan", {"photo_ids": GOOD})],
        [submit(GOOD, ["events_calendar > January 2027", "personas > 1. The Celebrating Couple"],
                gaps=["No truffle photo - shoot the truffle course before 15 Jan"])],
    ]
    plan = PlanningAgent(client=ScriptedClient(script), search_fn=fake_search).plan("2027-01", analysis())
    assert not plan.used_fallback and len(plan.posts) == 8
    assert plan.content_gaps[0] == "No truffle photo - shoot the truffle course before 15 Jan"
    assert any("Theophany" in g for g in plan.content_gaps)  # added by code, not by the model
    assert plan.status == "needs_review"                     # gaps always go to a human
    assert plan.posts[0].publish_at.startswith("2027-01-05T19:00")
    assert "events_calendar > January 2027" in plan.posts[0].sources
    assert [s.tool for s in plan.trace][:2] == ["get_events_for_month", "search_knowledge_base"]


def test_invented_source_is_rejected_then_fixed(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    script = [
        [("get_events_for_month", {})],
        [submit(GOOD, ["events_calendar > January 2027", "wikipedia > Greek holidays"])],   # invented source
        [submit(GOOD, ["events_calendar > January 2027"])],
    ]
    plan = PlanningAgent(client=ScriptedClient(script), search_fn=fake_search).plan("2027-01", analysis())
    rejected = [s for s in plan.trace if s.tool == "submit_plan" and s.summary.startswith("rejected")]
    assert rejected and "unknown sources" in rejected[0].summary
    assert not plan.used_fallback and len(plan.posts) == 8


def test_agent_failure_uses_fallback(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)

    class Down:
        models = None
        def generate_content(self, **kw):
            e = Exception("unavailable"); e.code = 503; raise e
    down = Down(); down.models = down
    plan = PlanningAgent(client=down, search_fn=fake_search).plan("2027-01", analysis())
    assert plan.used_fallback and plan.status == "needs_review" and len(plan.posts) == 8
    cats = [p.category for p in plan.posts]
    assert all(a != b for a, b in zip(cats, cats[1:]))


def test_too_few_candidates():
    plan = PlanningAgent(client=object(), search_fn=fake_search).plan("2027-01", analysis(n=5))
    assert plan.status == "needs_review" and len(plan.posts) == 5
    assert "upload more photos" in plan.warnings[0]


def test_post_after_event_rejected_and_unreachable_event_is_a_gap(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    late = ("submit_plan", {"photo_ids": GOOD,
                            "target_events": ["Theme: new beginnings", "Theme: x", "Theophany (Epiphany)"] + ["Theme: y"] * 5,
                            "rationales": ["fits"] * 8, "sources": ["events_calendar > January 2027"],
                            "content_gaps": []})
    script = [[("get_events_for_month", {})], [late],
              [submit(GOOD, ["events_calendar > January 2027"])]]
    plan = PlanningAgent(client=ScriptedClient(script), search_fn=fake_search).plan("2027-01", analysis())
    rejected = [s for s in plan.trace if s.tool == "submit_plan" and s.summary.startswith("rejected")]
    assert rejected and "cannot come after its event" in rejected[0].summary
    # Theophany (6 Jan) cannot be reached 3-7 days before by any regular slot (first slot 5 Jan)
    assert sum("Theophany" in g for g in plan.content_gaps) == 1
    assert any("Theophany" in g and "no regular slot" in g for g in plan.content_gaps)
    assert not any("New Year" in g for g in plan.content_gaps)          # closed day is ignored


def test_food_event_needs_a_photo_that_shows_the_food(monkeypatch):
    monkeypatch.setattr("app.tools.vision.time.sleep", lambda s: None)
    truffle_on_fish = ("submit_plan", {"photo_ids": GOOD,
                                       "target_events": ["Winter truffle season peak"] + ["Theme: x"] * 7,
                                       "rationales": ["fits"] * 8, "sources": ["events_calendar > January 2027"],
                                       "content_gaps": []})
    script = [[("get_events_for_month", {})], [truffle_on_fish],
              [submit(GOOD, ["events_calendar > January 2027"], gaps=["No truffle photo"])]]
    plan = PlanningAgent(client=ScriptedClient(script), search_fn=fake_search).plan("2027-01", analysis())
    rejected = [s for s in plan.trace if s.tool == "submit_plan" and s.summary.startswith("rejected")]
    assert rejected and "does not show ['truffle']" in rejected[0].summary
    assert "No truffle photo" in plan.content_gaps
