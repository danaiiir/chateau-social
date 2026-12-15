"""Check search quality: do questions find the right section, and do unanswerable questions find nothing?

Run from backend:  python -m scripts.eval_rag
"""
import json
from datetime import datetime

from app.config import REPO_DIR, settings
from app.rag.store import search

# (question, expected text in the hit label)  -- expected=None means "the knowledge base cannot answer this"
CASES = [
    ("What events and occasions are in January?", "events_calendar > January 2027"),
    ("How much is the Valentine's dinner for two?", "Special-occasion menus"),
    ("slow-cooked lamb with saffron", "Lamb with Kozani Saffron"),
    ("How many hashtags should a post have?", "instagram_guidelines > Hashtags"),
    ("Which emojis are we allowed to use?", "Emoji policy"),
    ("Who are our corporate / business customers?", "Business Host"),
    ("What day and time should we publish posts?", "Posting cadence"),
    ("Words we must never use in captions", "Words we avoid"),
    ("cocktail made with Chios mastiha", "Signature cocktails"),
    ("When is Clean Monday and what should we offer?", "March 2027"),
    ("Which days is the restaurant open?", "Who we are"),
    ("What KPIs do we report each month?", "KPIs"),
    ("Do you have free parking near the restaurant?", None),
    ("What is the head chef's name?", None),
    ("How much does a private wedding reception for 150 guests cost?", None),
    ("Is the restaurant wheelchair accessible?", None),
]


def main():
    rows, ok = [], 0
    ans_scores, unans_scores = [], []
    print(f"min_score = {settings.kb_min_score}\n")
    for q, expected in CASES:
        r = search(q, min_score=0.0)                       # get raw scores, judge threshold below
        top = r.hits[0] if r.hits else None
        found = r.best_score >= settings.kb_min_score
        if expected:
            hit = any(expected in f"{h.source_id} > {h.section}" for h in r.hits)
            passed = hit and found
            ans_scores.append(r.best_score)
        else:
            passed = not found
            unans_scores.append(r.best_score)
        ok += passed
        label = f"{top.source_id} > {top.section}"[:70] if top else "-"
        print(f"{'PASS' if passed else 'FAIL'}  {r.best_score:.3f}  {q[:55]:55}  -> {label}")
        rows.append({"question": q, "expected": expected, "best_score": r.best_score, "top": label, "pass": passed})

    print(f"\nPassed {ok}/{len(CASES)}")
    print(f"Answerable questions:   lowest top score {min(ans_scores):.3f}")
    print(f"Unanswerable questions: highest top score {max(unans_scores):.3f}")
    print("A good KB_MIN_SCORE lies between those two numbers.")

    out = REPO_DIR / "eval" / "results" / f"rag_eval_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"min_score": settings.kb_min_score, "cases": rows}, indent=2), encoding="utf-8")
    print(f"Saved {out.relative_to(REPO_DIR)}")


if __name__ == "__main__":
    main()