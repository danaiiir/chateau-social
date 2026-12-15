"""Posting slots for a month (source: instagram_guidelines > Posting cadence)."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, time

POSTS_PER_MONTH = 8
SLOTS = {1: time(19, 0), 4: time(13, 0)}          # weekday -> time: Tuesday 19:00, Friday 13:00
SCHEDULE_SOURCE = "instagram_guidelines > Posting cadence"


def parse_month(month: str) -> tuple[int, int]:
    """'2027-01' -> (2027, 1). Raises ValueError for anything else."""
    try:
        year, mon = (int(x) for x in month.split("-"))
        date(year, mon, 1)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"month must look like 2027-01, got {month!r}") from exc
    return year, mon


def month_label(month: str) -> str:
    year, mon = parse_month(month)
    return f"{calendar.month_name[mon]} {year}"


def posting_slots(month: str, n: int = POSTS_PER_MONTH) -> list[datetime]:
    """n Tue/Fri slots: 4 weeks starting from the first Tuesday; earlier slots fill a short month."""
    year, mon = parse_month(month)
    days = calendar.monthrange(year, mon)[1]
    all_slots = [datetime.combine(date(year, mon, d), SLOTS[date(year, mon, d).weekday()])
                 for d in range(1, days + 1) if date(year, mon, d).weekday() in SLOTS]
    first_tue = next(i for i, s in enumerate(all_slots) if s.weekday() == 1)
    chosen = all_slots[first_tue:first_tue + n]
    if len(chosen) < n:                                   # not enough after the first Tuesday
        chosen = all_slots[max(0, first_tue - (n - len(chosen))):first_tue] + chosen
    return chosen[:n]


# ------------------------------------------------------------------ events (parsed from the events calendar)
_EVENT = re.compile(r"^- \*\*(?P<when>[^*]+?)\s+[—-]\s+(?P<name>[^*]+?)\.?\*\*\s*(?P<details>.*)$")
_DATE = re.compile(r"^(?:[A-Za-z]{3}\s+)?(?P<day>\d{1,2})\s+(?P<mon>[A-Za-z]{3})")


def parse_events(text: str, month: str) -> list[dict]:
    """'- **Wed 6 Jan — Theophany (Epiphany).** Name day...' ->
    {"name": "Theophany (Epiphany)", "date": "2027-01-06", "when": "Wed 6 Jan", "details": ..., "closed": False}.
    Season-long items ("All January", "Mid January") get date None."""
    year, mon = parse_month(month)
    events = []
    for line in text.splitlines():
        m = _EVENT.match(line.strip())
        if not m:
            continue
        when, name, details = m["when"].strip(), m["name"].strip(), m["details"].strip()
        d = None
        dm = _DATE.match(when)
        if dm and dm["mon"].lower() == calendar.month_abbr[mon].lower():
            d = date(year, mon, int(dm["day"])).isoformat()
        events.append({"name": name, "date": d, "when": when, "details": details,
                       "closed": "closed" in details.lower()})
    return events


def theme_of_month(text: str) -> str | None:
    m = re.search(r"Theme of the month:\s*(.+)", text)
    return m.group(1).strip() if m else None
