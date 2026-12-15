"""Step 7: human review of a run - caption edits are re-checked, approvals, to-do items, run status."""
import pytest

from app.models import RunResult, Strategy
from app.review import set_todo, update_post
from test_planner import analysis
from test_writer import GOOD_CAPTION, plan_with_posts


def make_run():
    plan = plan_with_posts()
    strategy = Strategy(month="2027-01", summary="s", audiences=[], events=[], goals=[], kpis=[],
                        content_pillars=[], sources_used=[], todo=["Shoot the truffle course"])
    return RunResult(run_id="r1", month="2027-01", status="needs_review", analysis=analysis(),
                     plan=plan, strategy=strategy)


def test_edit_is_rechecked_and_blocks_approval():
    run = make_run()
    update_post(run, 1, caption="An EPIC deal!! Shaved truffle tonight.")
    post = run.plan.posts[0]
    assert post.edited and not post.approved
    assert any("deal" in i for i in post.caption_issues) and any("truffle" in i for i in post.caption_issues)
    with pytest.raises(ValueError):
        update_post(run, 1, approved=True)


def test_good_edit_can_be_approved_and_run_becomes_approved():
    run = make_run()
    for p in run.plan.posts:
        update_post(run, p.order, caption=GOOD_CAPTION, hashtags=["#FineDining", "#TastingMenu", "#Thessaloniki",
                                                                  "#WinterMenu", "#GreekWine", "#ChefsTable"])
        update_post(run, p.order, approved=True)
    assert run.status == "needs_review"              # to-do item still open
    set_todo(run, 0, True)
    assert run.status == "approved"
    set_todo(run, 0, False)
    assert run.status == "needs_review"


def test_unknown_post_and_todo():
    run = make_run()
    with pytest.raises(KeyError):
        update_post(run, 99, approved=True)
    with pytest.raises(KeyError):
        set_todo(run, 5, True)


def test_recheck_clears_issues_from_older_rules():
    from app.review import recheck_captions
    run = make_run()
    post = run.plan.posts[0]
    post.caption = "A shared ritual for the festive season. Reserve your table. 🍷"
    post.hashtags = ["#ChateauThessaloniki", "#FineDiningGreece", "#FineDining", "#TastingMenu",
                     "#Thessaloniki", "#WinterMenu", "#GreekWine", "#ChefsTable"]
    post.caption_issues = ["emoji in the first line"]                  # stored by the old rule
    post.review_flags = ["caption failed brand checks: emoji in the first line"]
    assert recheck_captions(run) is True
    assert post.caption_issues == [] and post.review_flags == []
    update_post(run, 1, approved=True)                                  # now allowed
    assert post.approved
