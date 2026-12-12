"""Child immunization, growth checks and postnatal visit schedule. Pure functions: no database access.

The vaccine list and visit days live in shared/vaccine_schedule.json so a district can review and change them
without touching code. Nothing here decides care; it lists what is due and flags readings for the worker.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCHEDULE_PATH = Path(__file__).resolve().parents[2] / "shared" / "vaccine_schedule.json"
SCHEDULE: dict[str, Any] = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
DOSES: list[dict] = SCHEDULE["doses"]
CODES = {d["code"] for d in DOSES}
GRACE = SCHEDULE["late_grace_days"]


def parse_day(value: str | date | None) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def age_days(dob: date, today: date | None = None) -> int:
    return ((today or date.today()) - dob).days


def age_months(dob: date, today: date | None = None) -> float:
    return round(age_days(dob, today) / 30.44, 1)


def estimate_dob(age_in_months: float, on: date) -> date:
    """Date of birth implied by "N months old" said on a given day."""
    return on - timedelta(days=round(age_in_months * 30.44))


def vaccine_card(dob: date | None, given: dict[str, str], today: date | None = None) -> list[dict]:
    """Every dose with its status. `given` maps dose code to the date it was given.

    given    already recorded
    due      the child is old enough and the dose is not late yet
    overdue  past the late limit and not given
    upcoming not due yet
    """
    today = today or date.today()
    out = []
    for d in DOSES:
        on = given.get(d["code"])
        row = {"code": d["code"], "name": d["name"], "given_on": on, "due_on": None, "status": "given" if on else "upcoming"}
        if dob:
            due = dob + timedelta(days=d["due_days"])
            late = dob + timedelta(days=d.get("late_after_days", d["due_days"] + GRACE))
            row["due_on"] = due.isoformat()
            if not on:
                row["status"] = "overdue" if today > late else "due" if today >= due else "upcoming"
        out.append(row)
    return out


def vaccine_summary(card: list[dict]) -> dict:
    return {"given": sum(r["status"] == "given" for r in card),
            "due": sum(r["status"] == "due" for r in card),
            "overdue": sum(r["status"] == "overdue" for r in card),
            "total": len(card)}


def next_vaccine_visit(card: list[dict]) -> dict | None:
    """The dose group that most needs a visit: overdue doses first, then due, by due date."""
    pending = [r for r in card if r["status"] in ("overdue", "due")]
    if not pending:
        return None
    worst = "overdue" if any(r["status"] == "overdue" for r in pending) else "due"
    rows = [r for r in pending if r["status"] == worst]
    return {"status": worst, "due_on": min(r["due_on"] for r in rows), "doses": rows}


# ---------------------------------------------------------------- postnatal visits

def postnatal_days(home_birth: bool = False) -> list[int]:
    return SCHEDULE["postnatal_visit_days_home_birth" if home_birth else "postnatal_visit_days"]


def postnatal_due(delivered_on: date, visit_dates: list[date], home_birth: bool = False,
                  today: date | None = None) -> dict | None:
    """Which scheduled home visit after delivery is missing today, or None.

    A scheduled day is met by any visit made from 2 days before it onward (so an early visit counts).
    Returns {"day": N, "due_on": date, "days_overdue": n, "of": total_visits}.
    """
    today = today or date.today()
    days = postnatal_days(home_birth)
    for d in days:
        due_on = delivered_on + timedelta(days=d)
        if due_on > today:
            return None
        met = any(v >= due_on - timedelta(days=2) for v in visit_dates)
        if not met:
            return {"day": d, "due_on": due_on, "days_overdue": (today - due_on).days, "of": len(days)}
    return None


# ---------------------------------------------------------------- growth

WEIGHT_DROP_KG = 0.3          # a drop this size between two weighings is flagged
MIN_GAIN_KG_PER_3_WEEKS = 0.2  # an infant should gain at least this over 3 or more weeks
INFANT_MONTHS = 12


def growth_flags(history: list[dict], fields: dict | None, age_in_months: float | None) -> list[dict]:
    """Weight checks across visits for a child. history is oldest first, each {"weight_kg", "at"}.

    Returns reasons shaped like the danger rules'. The server and the phone use the same numbers.
    """
    readings = [(parse_day(h.get("at")), float(h["weight_kg"])) for h in history if h.get("weight_kg") and parse_day(h.get("at"))]
    if fields and fields.get("weight_kg"):
        readings.append((parse_day(fields.get("at")) or date.today(), float(fields["weight_kg"])))
    if len(readings) < 2:
        return []
    (d0, w0), (d1, w1) = readings[-2], readings[-1]
    out = []
    if round(w0 - w1, 3) >= WEIGHT_DROP_KG:
        out.append({"code": "weight_loss", "level": "watch", "text": {
            "en": f"Weight down {w0 - w1:.1f} kg since the last visit ({w0:g} → {w1:g} kg)",
            "hi": f"पिछली भेंट से वज़न {w0 - w1:.1f} किलो कम ({w0:g} → {w1:g} किलो)",
            "mr": f"मागील भेटीपासून वजन {w0 - w1:.1f} किलो कमी ({w0:g} → {w1:g} किलो)",
            "bn": f"আগের ভিজিট থেকে ওজন {w0 - w1:.1f} কেজি কমেছে ({w0:g} → {w1:g} কেজি)",
            "te": f"గత సందర్శన నుండి బరువు {w0 - w1:.1f} కిలోలు తగ్గింది ({w0:g} → {w1:g} కిలోలు)"}})
    elif (age_in_months is not None and age_in_months < INFANT_MONTHS and (d1 - d0).days >= 21
          and round(w1 - w0, 3) < MIN_GAIN_KG_PER_3_WEEKS):
        out.append({"code": "growth_faltering", "level": "watch", "text": {
            "en": f"Little weight gain in {(d1 - d0).days} days ({w0:g} → {w1:g} kg)",
            "hi": f"{(d1 - d0).days} दिन में वज़न लगभग नहीं बढ़ा ({w0:g} → {w1:g} किलो)",
            "mr": f"{(d1 - d0).days} दिवसांत वजन फारसे वाढले नाही ({w0:g} → {w1:g} किलो)",
            "bn": f"{(d1 - d0).days} দিনে ওজন প্রায় বাড়েনি ({w0:g} → {w1:g} কেজি)",
            "te": f"{(d1 - d0).days} రోజుల్లో బరువు పెద్దగా పెరగలేదు ({w0:g} → {w1:g} కిలోలు)"}})
    return out
