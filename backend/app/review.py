"""Human review of a finished run (Step 7): edit captions (re-checked live), approve posts,
tick off to-do items. Works on the stored run JSON, so it is easy to test without a database."""
from __future__ import annotations

from .agent.writer import ContentWriter, check_caption, normalise_tags
from .models import RunResult

_checker: ContentWriter | None = None


def _rules() -> ContentWriter:
    global _checker
    if _checker is None:
        _checker = ContentWriter(client=object())          # only used for its banned words + dish list
    return _checker


def _photo_text(run: RunResult, photo_id: str) -> str:
    for p in run.analysis.photos if run.analysis else []:
        if p.photo_id == photo_id and p.vision:
            return f"{p.vision.description} {p.vision.dish_guess or ''}"
    return ""


def recompute_status(run: RunResult) -> None:
    """approved = every post approved and every to-do done; otherwise keep needs_review/completed."""
    if run.status in ("processing", "failed") or not run.plan:
        return
    todo_open = run.strategy and len(set(run.strategy.todo_done)) < len(run.strategy.todo)
    if all(p.approved for p in run.plan.posts) and not todo_open:
        run.status = "approved"
    elif run.status == "approved":
        run.status = "needs_review"


def update_post(run: RunResult, order: int, caption: str | None = None, hashtags: list[str] | None = None,
                approved: bool | None = None) -> RunResult:
    if not run.plan:
        raise ValueError("run has no plan")
    post = next((p for p in run.plan.posts if p.order == order), None)
    if post is None:
        raise KeyError(f"post {order} not found")
    if caption is not None or hashtags is not None:
        if caption is not None:
            post.caption = caption.strip()
        if hashtags is not None:
            post.hashtags = normalise_tags(hashtags)
        rules = _rules()
        post.caption_issues = check_caption(post.caption, post.hashtags, rules.banned, rules.dishes,
                                            photo_text=_photo_text(run, post.photo_id))
        post.edited = True
        post.review_flags = [f for f in post.review_flags if not f.startswith("caption failed brand checks")]
        if post.caption_issues:
            post.review_flags.append("caption failed brand checks: " + "; ".join(post.caption_issues))
        post.approved = False                                   # an edit needs a fresh approval
    if approved is not None:
        if approved and post.caption_issues:
            raise ValueError("fix the caption issues before approving: " + "; ".join(post.caption_issues))
        post.approved = approved
    recompute_status(run)
    return run


def set_todo(run: RunResult, index: int, done: bool) -> RunResult:
    if not run.strategy or not 0 <= index < len(run.strategy.todo):
        raise KeyError(f"to-do item {index} not found")
    items = set(run.strategy.todo_done)
    items.add(index) if done else items.discard(index)
    run.strategy.todo_done = sorted(items)
    recompute_status(run)
    return run


KEEP = ("cited unknown sources", "no knowledge-base source cited", "no caption returned")


def recheck_captions(run: RunResult) -> bool:
    """Re-run the caption checks with the CURRENT rules (rules can change after a run was made).
    Source-related issues from the writer are kept. Returns True if anything changed."""
    if not run.plan or run.status in ("processing", "failed"):
        return False
    rules, changed = _rules(), False
    for post in run.plan.posts:
        if not post.caption:
            continue
        kept = [i for i in post.caption_issues if i.startswith(KEEP)]
        issues = kept + check_caption(post.caption, post.hashtags, rules.banned, rules.dishes,
                                      photo_text=_photo_text(run, post.photo_id))
        if issues != post.caption_issues:
            post.caption_issues = issues
            post.review_flags = [f for f in post.review_flags if not f.startswith("caption failed brand checks")]
            if issues:
                post.review_flags.append("caption failed brand checks: " + "; ".join(issues))
            changed = True
    if changed:
        recompute_status(run)
    return changed
