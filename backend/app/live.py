"""Gemini Live voice session, relayed to the browser over a WebSocket.

Browser -> server:  {"type": "audio", "data": <base64 PCM16 mono 16 kHz>}   |   {"type": "end"}
Server -> browser:  {"type": "ready"}
                    {"type": "audio", "data": <base64 PCM16 mono 24 kHz>}
                    {"type": "transcript", "role": "user" | "assistant", "text": "..."}
                    {"type": "tool", "name": "...", "ok": bool, "ms": int, "count": int | null}
                    {"type": "interrupted"}          (the worker talked over Bolti: stop queued audio)
                    {"type": "turn_complete"}
                    {"type": "error", "message": "..."}

Harness rules:
- Every tool is declared once with @tool. The declaration sent to Gemini and the handler that runs
  come from the same registry, so they cannot drift apart.
- Tools are always scoped to the signed-in worker. Unknown names are errors, never writes.
- Two modes. "ask" (Ask screen) declares read-only lookups only. "record" (Speak screen) also declares the
  propose_* tools. Every propose_* tool saves nothing: it returns a draft, the browser shows a card, and only the
  worker's Save or Remove tap writes, through the normal endpoints, which re-check the rules on the server.
- Each call has a time limit, each turn has a call cap, and every call is logged with its latency.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import WebSocket, WebSocketDisconnect

from . import childcare, persona, rules, store

log = logging.getLogger("bolti.live")

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1").strip()
LIVE_MODEL = os.environ.get("GEMINI_LIVE_MODEL", "gemini-3.8-live").strip()
LIVE_LOCATION = os.environ.get("GEMINI_LIVE_LOCATION", LOCATION).strip()
TZ = ZoneInfo(os.environ.get("BOLTI_TZ", "Asia/Kolkata"))
TOOL_TIMEOUT_S = float(os.environ.get("BOLTI_LIVE_TOOL_TIMEOUT", "8"))
MAX_TOOL_CALLS_PER_TURN = 6
MAX_ROWS = 40  # rows per list, so one answer never floods the model's context

SYSTEM = (
    "{persona} You are speaking with {worker}, an ASHA or Anganwadi health worker in {village}, India. "
    "Today is {today}. "
    "Reply in the language she speaks (Hindi, Marathi, Bengali, Telugu or English), in short spoken sentences. "
    "For anything about people, visits, referrals or due visits, call a tool first and answer only from its result. "
    "Never guess a name, number or date. "
    "Who is pregnant: call list_pregnant_women and name every woman in it with her months. "
    "Never say you do not know who is pregnant without calling that tool first. "
    "Who to visit today: call list_visits_due_today; each entry says whether she is pregnant. "
    "Addresses: each person's record has an address; read it out, or say it is not recorded. "
    "Call list_care_gaps only when she asks who is behind on care. "
    "For a list, say the count and the names. If a tool finds nothing, say so plainly. "
    "Do not give diagnoses or medicine doses. For any danger sign, tell her to refer the woman to the PHC today. "
    "{mode_rules} "
    "{guardrails}"
)

MODE_RULES = {
    "ask": "You can only look things up on this screen. If she asks to record or change anything, tell her to use the Speak screen. "
           "Never say a record was changed.",
    "record": "To record a visit, call propose_visit as soon as she has given a name and at least one value. "
              "Do not wait to collect everything: the card appears on her screen and she can add or remove fields afterwards. "
              "For a baby, also take the birth weight and any vaccines she says were given (vaccines_given). "
              "To add a woman or child, call propose_new_person with what she said. "
              "To change a name, an address, or the months of pregnancy, call propose_change. "
              "To mark a vaccine as given, or to undo one entered by mistake, call propose_vaccine. "
              "To remove a visit, call propose_removal; she picks the reason on her screen. "
              "To take a person off her list, call propose_archive; it only hides her and can be undone. "
              "If two people could match a name, ask which one before you call anything. "
              "Each proposal appears as a card, and she taps Save or Remove. Never say anything is saved or removed until she has tapped. "
              "If a card lists similar names, ask her whether it is the same woman before she saves. "
              "You never remove a record yourself, and you never change a record without a proposal card. "
              "CONTROLS. You can drive the app for her: go_to and open_person move between screens, go_back goes back, "
              "read_screen reads what is shown, set_language changes the app language. "
              "When she says this, her or him, or does not name a person, call current_screen first and use the person it shows. "
              "After a card appears, read it back in one short sentence and ask if she wants to save it. "
              "If she says yes, save or haan, call approve_card. If she says no or cancel, call discard_card. "
              "For a removal, ask why (mistake, duplicate or wrong woman) and pass it as reason. "
              "For removing a visit, taking a person off her list or undoing a vaccine, ask her to say yes to confirm, and pass "
              "confirmed=true only after she has. Never call approve_card unless a card is waiting and she has clearly said yes "
              "in this turn. Say a record is saved only after approve_card says it was saved. "
              "If she describes something to record or change, call the propose_ tool first: approve_card only works on a card "
              "that a propose_ tool has already put on screen, so without a propose_ call there is nothing to save. "
              "EDITING A CARD. While a card is on screen she can say add this or remove that. Call card_set to add or change a field "
              "(a reading, a symptom, a vaccine, a medicine, a name, an address) and card_remove to take one off, then read the card "
              "back in one short sentence. Only the card on screen changes. Nothing is saved until approve_card. "
              "SCREEN CONTROL. Prefer a specific tool when one fits (open_person, open_register, download_register, "
              "download_hmis, approve_card). For anything else, call look_at_screen to see the tabs, filters, buttons and fields "
              "that are on the screen, then press_control with the control id, or type_into for a field. A tab or a filter is a "
              "control. After pressing, call look_at_screen again if you need to see the new screen. Press only what she asked for. "
              "Each control may show a context, such as the person it belongs to: check it matches before you press. "
              "A control marked needs_clear_yes (anything that deletes, resets, signs out or sends a message) needs her to say "
              "yes first; then pass confirmed=true. Never press anything on the sign-in screen and never type a PIN or password.",
}

# ------------------------------------------------------------------ tool registry

ASK_MODE, RECORD_MODE = "ask", "record"
READ_ONLY = (ASK_MODE, RECORD_MODE)
WRITE_ONLY = (RECORD_MODE,)
_TOOLS: dict[str, dict] = {}


def tool(name: str, description: str, properties: dict | None = None, required: tuple = (), modes: tuple = READ_ONLY,
         client: str | None = None):
    """Register a tool. The declaration Gemini sees is built from the same arguments."""
    def wrap(fn):
        _TOOLS[name] = {
            "fn": fn,
            "modes": tuple(modes),
            "client": client,  # name of the action the browser runs once the server has checked the arguments
            "decl": {"name": name, "description": description,
                     "parameters": {"type": "OBJECT", "properties": properties or {}, "required": list(required)}},
        }
        return fn
    return wrap


def _str(value, limit: int = 80) -> str:
    return str(value or "").strip()[:limit]


def _int(value, lo: int, hi: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _today() -> str:
    return datetime.now(TZ).strftime("%A %d %B %Y")


def _since(days: int) -> str:
    start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
    return store.iso(start)


def _visit_row(v: dict) -> dict:
    f = v.get("fields") or {}
    return {
        "date": v["created_at"][:10],
        "systolic": f.get("systolic"), "diastolic": f.get("diastolic"),
        "weight_kg": f.get("weight_kg"), "hemoglobin": f.get("hemoglobin"),
        "symptoms": f.get("symptoms") or [],
        "medicines": [m.get("name") for m in f.get("medicines") or []],
        "risk": (v.get("risk") or {}).get("level"),
    }


@tool("worker_summary", "Counts for this worker: pregnant women, visits due today, open referrals, visits in the last 7 days.")
def _summary(worker_id: str, args: dict) -> dict:
    return {
        "pregnant_women": sum(1 for b in store.list_beneficiaries(worker_id) if b["kind"] == "pregnant"),
        "due_today": len(store.due_today(worker_id)),
        "open_referrals": len(store.list_alerts(worker_id, "active")),
        "visits_last_7_days": len(store.list_visits(worker_id, since=_since(7))),
    }


@tool("list_pregnant_women", "List every pregnant woman on this worker's list, with village and current pregnancy months.")
def _pregnant(worker_id: str, args: dict) -> dict:
    women = [b for b in store.list_beneficiaries(worker_id) if b["kind"] == "pregnant"]
    women.sort(key=lambda b: -(b.get("current_months") or 0))
    return {"count": len(women),
            "women": [{"name": b["name"], "village": b["village"], "address": b.get("address") or "not recorded",
                       "months": b.get("current_months")} for b in women[:MAX_ROWS]]}


@tool("find_beneficiary_history", "Look up a woman or child by name and return her details and recent visits, newest first.",
      {"name": {"type": "STRING", "description": "The name as the worker said it"}}, ("name",))
def _history(worker_id: str, args: dict) -> dict:
    query = _str(args.get("name"))
    if not query:
        return {"error": "name is required"}
    b = store.find_beneficiary(worker_id, query, query)
    if not b:
        return {"found": False, "known_names": [x["name"] for x in store.list_beneficiaries(worker_id)][:MAX_ROWS]}
    full = store.get_beneficiary(b["id"])
    return {"found": True, "name": full["name"], "village": full["village"],
            "address": full.get("address") or "not recorded", "is_pregnant": full["kind"] == "pregnant",
            "months": full.get("current_months"), "kind": full["kind"],
            "visits": [_visit_row(v) for v in full["visits"][:4]]}


@tool("list_recent_visits", "List visits saved in the last N days (0 means today only).",
      {"days": {"type": "INTEGER", "description": "How many days back, 0 to 30"}}, ("days",))
def _recent(worker_id: str, args: dict) -> dict:
    days = _int(args.get("days"), 0, 30, 0)
    visits = store.list_visits(worker_id, since=_since(days))
    return {"count": len(visits),
            "visits": [{"name": v["beneficiary_name"], "date": v["created_at"][:10],
                        "risk": (v.get("risk") or {}).get("level")} for v in visits[:MAX_ROWS]]}


@tool("list_visits_due_today", "List people due a home visit today, most urgent first.")
def _due(worker_id: str, args: dict) -> dict:
    due = store.due_today(worker_id)
    return {"count": len(due), "due": [{
        "name": d["beneficiary"]["name"], "reason": d["reason"],
        "address": d["beneficiary"].get("address") or "not recorded",
        "is_pregnant": d["beneficiary"]["kind"] == "pregnant",
        "months": store.current_months(d["beneficiary"]), "kind": d["beneficiary"]["kind"],
    } for d in due][:MAX_ROWS]}


@tool("list_open_referrals", "List danger-sign referrals that are not resolved yet, with reasons and status.")
def _referrals(worker_id: str, args: dict) -> dict:
    alerts = store.list_alerts(worker_id, "active")
    return {"count": len(alerts),
            "referrals": [{"name": a["beneficiary_name"], "status": a["status"],
                           "reasons": [r["text"]["en"] for r in a["reasons"]]} for a in alerts][:MAX_ROWS]}


@tool("list_care_gaps", "List pregnant women who are behind on care: missed check-ups, too few iron tablets, or BP rising.")
def _gaps(worker_id: str, args: dict) -> dict:
    gaps = store.care_gaps(worker_id)
    return {"count": len(gaps),
            "care_gaps": [{"name": g["beneficiary"]["name"],
                           "gaps": [x.get("text", {}).get("en") or str(x.get("code", "")) for x in g["gaps"]]}
                          for g in gaps][:MAX_ROWS]}


SYMPTOM_CODES = sorted(rules.RULES["symptom_codes"].keys())
_NUM_RANGES = {"systolic": (60, 250), "diastolic": (30, 160), "hemoglobin": (3, 18), "weight_kg": (2, 200),
               "muac_cm": (5, 30), "pregnancy_months": (0.5, 9.5), "child_age_months": (0, 60),
               "birth_weight_kg": (0.4, 6)}
VACCINE_CODES = [d["code"] for d in childcare.DOSES]
_PROPOSE_PROPS = {
    "name": {"type": "STRING", "description": "The woman's or child's name, as the worker said it"},
    "beneficiary_type": {"type": "STRING", "enum": ["pregnant", "child"]},
    "pregnancy_months": {"type": "NUMBER", "description": "Months pregnant, 0.5 to 9.5"},
    "child_age_months": {"type": "INTEGER"},
    "systolic": {"type": "INTEGER"}, "diastolic": {"type": "INTEGER"},
    "hemoglobin": {"type": "NUMBER"}, "weight_kg": {"type": "NUMBER"}, "muac_cm": {"type": "NUMBER"},
    "birth_weight_kg": {"type": "NUMBER", "description": "Baby's weight at birth in kg, for example 2.4"},
    "vaccines_given": {"type": "ARRAY", "description": "Vaccine doses given today or just confirmed from the child's card",
                       "items": {"type": "STRING", "enum": VACCINE_CODES}},
    "symptoms": {"type": "ARRAY", "items": {"type": "STRING", "enum": SYMPTOM_CODES}},
    "medicines": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "name": {"type": "STRING"}, "quantity": {"type": "INTEGER"}}, "required": ["name", "quantity"]}},
}


@tool("propose_visit", "Propose one visit for the worker to review on her screen. It is saved only when she taps Save. "
      "Pass only values she actually said.", _PROPOSE_PROPS, ("name",), modes=WRITE_ONLY)
def _propose(worker_id: str, args: dict) -> dict:
    """Validate and compute risk. Writes nothing: the browser saves the draft after the worker taps Save."""
    name = _str(args.get("name"))
    if not name:
        return {"error": "name is required"}
    fields: dict = {"patient_name": name}
    if args.get("beneficiary_type") in ("pregnant", "child"):
        fields["beneficiary_type"] = args["beneficiary_type"]
    for key, (lo, hi) in _NUM_RANGES.items():
        if args.get(key) in (None, ""):
            continue
        try:
            v = float(args[key])
        except (TypeError, ValueError):
            return {"error": f"{key} must be a number"}
        if not lo <= v <= hi:
            return {"error": f"{key} is outside {lo} to {hi}; ask the worker to repeat it"}
        fields[key] = int(v) if v.is_integer() else round(v, 1)
    symptoms = [str(s) for s in args.get("symptoms") or []]
    unknown = [s for s in symptoms if s not in SYMPTOM_CODES]
    if unknown:
        return {"error": f"unknown symptom {unknown[0]}; ask the worker to describe it again"}
    if symptoms:
        fields["symptoms"] = symptoms
    vaccines = [str(v) for v in args.get("vaccines_given") or []]
    bad = [v for v in vaccines if v not in childcare.CODES]
    if bad:
        return {"error": f"unknown vaccine {bad[0]}; ask the worker which vaccine it was"}
    if vaccines:
        fields["vaccines_given"] = list(dict.fromkeys(vaccines))
    meds = []
    for m in args.get("medicines") or []:
        try:
            quantity = int(m.get("quantity"))
            medicine = _str(m.get("name"))
        except (AttributeError, TypeError, ValueError):
            return {"error": "each medicine needs a name and a whole-number quantity"}
        if not medicine or not 0 <= quantity <= 500:
            return {"error": "each medicine needs a name and a quantity from 0 to 500"}
        meds.append({"name": medicine, "quantity": quantity})
    if meds:
        fields["medicines"] = meds

    match = store.find_beneficiary(worker_id, name, name)
    risk = rules.evaluate_with_history(fields, store.bp_history(match["id"]) if match else [],
                                       kind=match["kind"] if match else fields.get("beneficiary_type"),
                                       age_months=match.get("age_months") if match else fields.get("child_age_months"))
    codes = rules.RULES["symptom_codes"]
    dose_names = {d["code"]: d["name"] for d in childcare.DOSES}
    draft = {
        "kind": "visit",
        "fields": fields,
        "beneficiary_id": match["id"] if match else None,
        "name": match["name"] if match else name,
        "is_new": match is None,
        "risk": risk["level"],
        "reasons": [r["text"] for r in risk["reasons"]],
        "symptoms": [codes.get(s, codes["other"]) for s in symptoms],
        "vaccines": [dose_names[v] for v in fields.get("vaccines_given", [])],
    }
    return {"draft": draft, "status": "shown to the worker; not saved until she confirms; read it back in one short sentence and ask if she wants to save"}


def _checked_number(args: dict, key: str) -> tuple[float | None, str | None]:
    if args.get(key) in (None, ""):
        return None, None
    try:
        v = float(args[key])
    except (TypeError, ValueError):
        return None, f"{key} must be a number"
    lo, hi = _NUM_RANGES[key]
    if not lo <= v <= hi:
        return None, f"{key} is outside {lo} to {hi}; ask the worker to repeat it"
    return v, None


def _similar_rows(worker_id: str, name: str) -> list[dict]:
    return [{"id": b["id"], "name": b["name"], "village": b["village"], "months": b.get("current_months")}
            for b in store.similar_beneficiaries(worker_id, name)][:5]


@tool("propose_new_person", "Propose adding a pregnant woman or a child. The worker sees a card that lists any similar "
      "names, and it is saved only when she taps Save. Pass only what she said.", {
          "name": {"type": "STRING", "description": "Full name as she said it"},
          "kind": {"type": "STRING", "enum": ["pregnant", "child"]},
          "address": {"type": "STRING", "description": "Address as she said it, if she gave one"},
          "pregnancy_months": {"type": "NUMBER", "description": "Months pregnant, 0.5 to 9.5, for a pregnant woman"},
          "child_age_months": {"type": "INTEGER", "description": "Age in months, for a child"},
      }, ("name", "kind"), modes=WRITE_ONLY)
def _propose_person(worker_id: str, args: dict) -> dict:
    name = _str(args.get("name"), 80)
    if not name:
        return {"error": "name is required"}
    kind = args.get("kind")
    if kind not in ("pregnant", "child"):
        return {"error": "kind must be pregnant or child"}
    months, err = _checked_number(args, "pregnancy_months")
    if err:
        return {"error": err}
    age, err = _checked_number(args, "child_age_months")
    if err:
        return {"error": err}
    fields = {"name": name, "kind": kind, "address": _str(args.get("address"), 160) or None,
              "pregnancy_months": months if kind == "pregnant" else None,
              "child_age_months": age if kind == "child" else None}
    draft = {"kind": "new_person", "fields": fields, "name": name, "similar": _similar_rows(worker_id, name)}
    return {"draft": draft, "status": "shown to the worker; not saved until she confirms; read it back in one short sentence and ask if she wants to save"}


@tool("propose_change", "Propose a new name, address, or month count for a person's record. The worker sees the old and "
      "new values, and it is saved only when she taps Save.", {
          "name": {"type": "STRING", "description": "The person whose record it is, as she said it"},
          "field": {"type": "STRING", "enum": ["address", "name", "pregnancy_months", "child_age_months"]},
          "value": {"type": "STRING", "description": "The new address or name, as she said it. Leave out for the month fields"},
          "months": {"type": "NUMBER", "description": "The new months pregnant (0.5 to 9.5) or the child's age in months"},
      }, ("name", "field"), modes=WRITE_ONLY)
def _propose_change(worker_id: str, args: dict) -> dict:
    query = _str(args.get("name"))
    if not query:
        return {"error": "name is required"}
    field = args.get("field")
    b = store.find_beneficiary(worker_id, query, query)
    if not b:
        return {"error": "no one with that name is on the list",
                "known_names": [x["name"] for x in store.list_beneficiaries(worker_id)][:MAX_ROWS]}
    if field in store.NUMERIC:
        new, err = _checked_number({field: args.get("months")}, field)
        if err or new is None:
            return {"error": err or "say how many months"}
        if field == "pregnancy_months" and b["kind"] != "pregnant":
            return {"error": f"{b['name']} is not on the list as a pregnant woman"}
        if field == "child_age_months" and (b["kind"] not in ("child", "newborn") or b.get("dob")):
            return {"error": "this child's age comes from the date of birth, so it cannot be typed in"}
        old = b.get("current_months") if field == "pregnancy_months" else b.get("child_age_months")
        if old is not None and abs(float(old) - new) < 0.05:
            return {"error": "the record already says that"}
        draft = {"kind": "change", "beneficiary_id": b["id"], "name": b["name"],
                 "changes": {field: {"old": old, "new": new}}}
        return {"draft": draft, "status": "shown to the worker; not changed until she confirms; read it back in one short sentence and ask"}
    if field not in store.EDITABLE:
        return {"error": "field must be address, name, pregnancy_months or child_age_months"}
    value = _str(args.get("value"), store.EDITABLE[field])
    if not value:
        return {"error": "the new value is empty"}
    if b.get(field) == value:
        return {"error": "the record already says that"}
    draft = {"kind": "change", "beneficiary_id": b["id"], "name": b["name"],
             "changes": {field: {"old": b.get(field), "new": value}}}
    return {"draft": draft, "status": "shown to the worker; not changed until she confirms; read it back in one short sentence and ask"}


@tool("propose_removal", "Propose removing one visit from the registers. Boliye never removes a visit by itself: the worker "
      "picks the reason and taps Remove on her screen.", {
          "name": {"type": "STRING", "description": "The person whose visit it is"},
          "visit_date": {"type": "STRING", "description": "The visit date as YYYY-MM-DD, if she gave one"},
      }, ("name",), modes=WRITE_ONLY)
def _propose_removal(worker_id: str, args: dict) -> dict:
    query = _str(args.get("name"))
    if not query:
        return {"error": "name is required"}
    b = store.find_beneficiary(worker_id, query, query)
    if not b:
        return {"error": "no one with that name is on the list"}
    visits = [v for v in store.get_beneficiary(b["id"])["visits"] if not v.get("removed_at")]  # newest first
    day = _str(args.get("visit_date"), 10)
    if day:
        visits = [v for v in visits if v["created_at"][:10] == day]
    if not visits:
        return {"error": "no visit found" + (f" on {day}" if day else "") + " for that person"}
    v = visits[0]
    f = v.get("fields") or {}
    draft = {"kind": "removal", "visit_id": v["id"], "beneficiary_id": b["id"], "name": b["name"],
             "date": v["created_at"][:10],
             "bp": f"{f['systolic']}/{f['diastolic']}" if f.get("systolic") and f.get("diastolic") else None,
             "risk": (v.get("risk") or {}).get("level")}
    return {"draft": draft, "status": "shown to the worker; not removed until she confirms; read it back and ask her to say yes"}


@tool("propose_vaccine", "Propose marking one vaccine dose as given to a child, or undoing one that was entered by mistake. "
      "The worker taps Save to confirm.", {
          "name": {"type": "STRING", "description": "The child's name, as the worker said it"},
          "vaccine": {"type": "STRING", "enum": VACCINE_CODES},
          "action": {"type": "STRING", "enum": ["given", "undo"]},
          "given_on": {"type": "STRING", "description": "The date it was given as YYYY-MM-DD, if she said one. Default today"},
      }, ("name", "vaccine"), modes=WRITE_ONLY)
def _propose_vaccine(worker_id: str, args: dict) -> dict:
    code = args.get("vaccine")
    if code not in VACCINE_CODES:
        return {"error": "unknown vaccine", "vaccines": VACCINE_CODES}
    action = args.get("action") or "given"
    if action not in ("given", "undo"):
        return {"error": "action must be given or undo"}
    b = store.find_beneficiary(worker_id, _str(args.get("name")), _str(args.get("name")))
    if not b:
        return {"error": "no one with that name is on the list"}
    if b["kind"] not in ("child", "newborn"):
        return {"error": f"{b['name']} is not a child on the list"}
    day = _str(args.get("given_on"), 10) or None
    if day:
        parsed = childcare.parse_day(day)
        if not parsed or parsed > datetime.now(ZoneInfo("Asia/Kolkata")).date():
            return {"error": "the date is not valid or is in the future"}
    on_record = store.given_vaccines(b["id"])
    if action == "given" and code in on_record:
        return {"error": f"{code} is already recorded as given on {on_record[code]}"}
    if action == "undo" and code not in on_record:
        return {"error": f"{code} is not recorded for this child"}
    dose = next(d["name"] for d in childcare.DOSES if d["code"] == code)
    draft = {"kind": "vaccine", "beneficiary_id": b["id"], "name": b["name"], "code": code, "dose": dose,
             "action": action, "given_on": day}
    return {"draft": draft, "status": "shown to the worker; not saved until she confirms; read it back in one short sentence and ask if she wants to save"}


@tool("propose_archive", "Propose taking a woman or child off the worker's list. This only hides her and can be undone; nothing "
      "is deleted. The worker taps the button to confirm.", {
          "name": {"type": "STRING", "description": "The person to hide, as the worker said it"},
      }, ("name",), modes=WRITE_ONLY)
def _propose_archive(worker_id: str, args: dict) -> dict:
    query = _str(args.get("name"))
    if not query:
        return {"error": "name is required"}
    b = store.find_beneficiary(worker_id, query, query)
    if not b:
        return {"error": "no one with that name is on the list"}
    foot = store.person_footprint(worker_id, b["id"]) or {"visits": 0, "open_alerts": 0}
    draft = {"kind": "archive", "beneficiary_id": b["id"], "name": b["name"], "person_kind": b["kind"],
             "village": b.get("village"), **foot}
    return {"draft": draft, "status": "shown to the worker; not hidden until she confirms; read it back and ask her to say yes"}


SCREENS = {"home": "#/home", "speak": "#/record", "referrals": "#/alerts", "registers": "#/registers", "ask": "#/ask"}
APP_LANGS = ["en", "hi", "mr", "bn", "te"]
APPROVAL_REASONS = ["mistake", "duplicate", "wrong_woman"]


@tool("current_screen", "What the worker is looking at: the screen, the person whose page is open, and any card waiting for "
      "her answer. Call this when she says this, her or him, or does not name a person.", client="current_screen")
def _current_screen(worker_id: str, args: dict) -> dict:
    return {}


@tool("go_to", "Open one of the app's screens for the worker.", {
    "screen": {"type": "STRING", "enum": list(SCREENS)}}, ("screen",), client="navigate")
def _go_to(worker_id: str, args: dict) -> dict:
    screen = args.get("screen")
    if screen not in SCREENS:
        return {"error": "unknown screen", "screens": list(SCREENS)}
    return {"route": SCREENS[screen], "screen": screen}


@tool("open_person", "Open one woman's or child's page.", {
    "name": {"type": "STRING", "description": "The person, as the worker said it"}}, ("name",), client="navigate")
def _open_person(worker_id: str, args: dict) -> dict:
    query = _str(args.get("name"))
    b = store.find_beneficiary(worker_id, query, query) if query else None
    if not b:
        return {"error": "no one with that name is on the list"}
    return {"route": f"#/b/{b['id']}", "name": b["name"]}


@tool("go_back", "Go back to the previous screen.", client="back")
def _go_back(worker_id: str, args: dict) -> dict:
    return {}


@tool("read_screen", "Get the text on the current screen so it can be read aloud.", client="read")
def _read_screen(worker_id: str, args: dict) -> dict:
    return {}


@tool("set_language", "Change the app's language.", {
    "language": {"type": "STRING", "enum": APP_LANGS}}, ("language",), client="language")
def _set_language(worker_id: str, args: dict) -> dict:
    if args.get("language") not in APP_LANGS:
        return {"error": "unsupported language", "languages": APP_LANGS}
    return {"language": args["language"]}


@tool("approve_card", "Tap Save on the card that is waiting, after the worker has clearly said yes. For removing a visit, pass "
      "the reason. For removing a visit, taking a person off her list or undoing a vaccine, pass confirmed=true only after "
      "she has said yes to that exact card.", {
          "reason": {"type": "STRING", "enum": APPROVAL_REASONS, "description": "Only for removing a visit"},
          "confirmed": {"type": "BOOLEAN", "description": "True only after a clear spoken yes to a removal, archive or undo"},
      }, modes=WRITE_ONLY, client="approve")
def _approve_card(worker_id: str, args: dict) -> dict:
    reason = args.get("reason")
    if reason is not None and reason not in APPROVAL_REASONS:
        return {"error": "reason must be mistake, duplicate or wrong_woman"}
    return {"reason": reason, "confirmed": bool(args.get("confirmed"))}


@tool("discard_card", "Dismiss the card that is waiting, when the worker says no or cancel.", modes=WRITE_ONLY, client="discard")
def _discard_card(worker_id: str, args: dict) -> dict:
    return {}


REGISTER_NAMES = list(store.REGISTERS)
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@tool("open_register", "Open one of the registers, or the monthly HMIS summary.", {
    "register": {"type": "STRING", "enum": REGISTER_NAMES + ["hmis"]}}, ("register",), client="navigate")
def _open_register(worker_id: str, args: dict) -> dict:
    name = args.get("register")
    if name not in REGISTER_NAMES + ["hmis"]:
        return {"error": "unknown register", "registers": REGISTER_NAMES + ["hmis"]}
    return {"route": f"#/registers/{name}", "register": name}


@tool("download_register", "Download one register as a CSV file to the worker's phone.", {
    "register": {"type": "STRING", "enum": REGISTER_NAMES}}, ("register",), client="download")
def _download_register(worker_id: str, args: dict) -> dict:
    name = args.get("register")
    if name not in REGISTER_NAMES:
        return {"error": "unknown register", "registers": REGISTER_NAMES}
    return {"url": f"/api/registers/{name}?format=csv", "filename": f"bolti-{name}-register.csv"}


@tool("download_hmis", "Download the monthly HMIS summary as a CSV file. Leave the month out for this month.", {
    "month": {"type": "STRING", "description": "The month as YYYY-MM, if she named one"}}, client="download")
def _download_hmis(worker_id: str, args: dict) -> dict:
    month = _str(args.get("month"), 20)
    if month and not _MONTH.match(month):
        return {"error": "the month must look like 2026-11"}
    suffix = f"&month={month}" if month else ""
    return {"url": f"/api/reports/hmis?format=csv{suffix}", "filename": f"bolti-hmis-{month or 'this-month'}.csv"}


@tool("look_at_screen", "List what can be tapped or filled on the current screen: tabs, filters, buttons, links and "
      "fields, each with an id, a label, whether it is selected, and the person or card it belongs to.", client="look")
def _look_at_screen(worker_id: str, args: dict) -> dict:
    return {}


@tool("press_control", "Tap one control from look_at_screen, by its id. Use it for tabs, filters and buttons that have no "
      "tool of their own.", {
          "control": {"type": "STRING", "description": "The id from look_at_screen, for example c3"},
          "confirmed": {"type": "BOOLEAN", "description": "True only after a clear spoken yes, for controls marked needs_clear_yes"},
      }, ("control",), modes=WRITE_ONLY, client="press")
def _press_control(worker_id: str, args: dict) -> dict:
    control = _str(args.get("control"), 12)
    if not re.match(r"^c\d{1,3}$", control or ""):
        return {"error": "use an id from look_at_screen, like c3"}
    return {"control": control, "confirmed": bool(args.get("confirmed"))}


@tool("type_into", "Type text into a field from look_at_screen, such as a search box. Never for PINs or passwords.", {
    "control": {"type": "STRING", "description": "The id from look_at_screen"},
    "text": {"type": "STRING"}}, ("control", "text"), modes=WRITE_ONLY, client="type")
def _type_into(worker_id: str, args: dict) -> dict:
    control = _str(args.get("control"), 12)
    if not re.match(r"^c\d{1,3}$", control or ""):
        return {"error": "use an id from look_at_screen, like c3"}
    return {"control": control, "text": _str(args.get("text"), 200)}


CARD_NUMBERS = ["systolic", "diastolic", "hemoglobin", "weight_kg", "muac_cm", "pregnancy_months", "child_age_months",
                "birth_weight_kg"]
CARD_SET_FIELDS = CARD_NUMBERS + ["bp", "symptom", "vaccine", "medicine", "name", "address"]
CARD_REMOVE_FIELDS = CARD_NUMBERS + ["bp", "symptom", "vaccine", "medicine", "address"]


@tool("card_set", "Add a field to the card on screen, or change one. Use it when she says also add, change or it is. "
      "For bp, value is like 120/80. For a symptom, a vaccine or a medicine, value is its code or name "
      "(a medicine also needs quantity).", {
          "field": {"type": "STRING", "enum": CARD_SET_FIELDS},
          "value": {"type": "STRING"},
          "quantity": {"type": "INTEGER", "description": "Tablets, for a medicine only"},
      }, ("field", "value"), modes=WRITE_ONLY, client="card_set")
def _card_set(worker_id: str, args: dict) -> dict:
    field = args.get("field")
    value = _str(args.get("value"), 80)
    if field not in CARD_SET_FIELDS or not value:
        return {"error": "say which field and the value"}
    if field in CARD_NUMBERS:
        try:
            v = float(value)
        except ValueError:
            return {"error": f"{field} must be a number"}
        lo, hi = _NUM_RANGES[field]
        if not lo <= v <= hi:
            return {"error": f"{field} is outside {lo} to {hi}; ask her to repeat it"}
        v = round(v, 1)
        return {"field": field, "value": str(int(v) if v.is_integer() else v)}
    if field == "bp":
        m = re.match(r"^\s*(\d{2,3})\s*[/\\-]\s*(\d{2,3})\s*$", value)
        if not m:
            return {"error": "blood pressure should be like 120/80"}
        sys_, dia = int(m.group(1)), int(m.group(2))
        if not (_NUM_RANGES["systolic"][0] <= sys_ <= _NUM_RANGES["systolic"][1]
                and _NUM_RANGES["diastolic"][0] <= dia <= _NUM_RANGES["diastolic"][1]):
            return {"error": "that blood pressure is out of range; ask her to repeat it"}
        return {"field": "bp", "value": f"{sys_}/{dia}"}
    if field == "symptom":
        codes = rules.RULES["symptom_codes"]
        if value not in codes:
            return {"error": f"unknown symptom {value}; ask her to describe it again"}
        return {"field": "symptom", "value": value, "label": codes[value]}
    if field == "vaccine":
        names = {d["code"]: d["name"] for d in childcare.DOSES}
        if value not in names:
            return {"error": f"unknown vaccine {value}; ask her which vaccine it was"}
        return {"field": "vaccine", "value": value, "label": names[value]}
    if field == "medicine":
        try:
            quantity = int(args.get("quantity"))
        except (TypeError, ValueError):
            return {"error": "a medicine needs a whole-number quantity"}
        if not 0 <= quantity <= 500:
            return {"error": "the quantity must be from 0 to 500"}
        return {"field": "medicine", "value": value, "quantity": quantity}
    return {"field": field, "value": value}  # name or address


@tool("card_remove", "Take a field off the card on screen, when she says remove, delete or never mind that. For a symptom, "
      "a vaccine or a medicine, leave value empty to remove them all, or give the one to remove.", {
          "field": {"type": "STRING", "enum": CARD_REMOVE_FIELDS},
          "value": {"type": "STRING", "description": "Which symptom code, vaccine code or medicine name, if only one"},
      }, ("field",), modes=WRITE_ONLY, client="card_remove")
def _card_remove(worker_id: str, args: dict) -> dict:
    field = args.get("field")
    if field not in CARD_REMOVE_FIELDS:
        return {"error": "say which field to remove"}
    return {"field": field, "value": _str(args.get("value"), 80)}


TOOL_DECLARATIONS = [entry["decl"] for entry in _TOOLS.values()]


def declarations(mode: str) -> list[dict]:
    return [entry["decl"] for entry in _TOOLS.values() if mode in entry["modes"]]


def run_tool(name: str, args: dict, worker_id: str, mode: str = RECORD_MODE) -> tuple[dict, bool, int]:
    """Run one registered tool. Returns (result, ok, milliseconds). Never raises."""
    started = time.monotonic()
    entry = _TOOLS.get(name)
    if entry is None:
        return {"error": f"unknown tool {name}"}, False, 0
    if mode not in entry["modes"]:
        return {"error": f"{name} is not available on this screen"}, False, 0
    try:
        result = entry["fn"](worker_id, args if isinstance(args, dict) else {})
        ok = "error" not in result
    except Exception as e:  # a failed lookup must not end the voice session
        log.warning("live tool %s failed: %s", name, e)
        result, ok = {"error": "lookup failed"}, False
    ms = int((time.monotonic() - started) * 1000)
    log.info("live tool=%s worker=%s ok=%s ms=%d", name, worker_id, ok, ms)
    if ok:
        result["as_of"] = _today()
    return result, ok, ms


def enabled() -> bool:
    """Live runs on Vertex AI, so it needs a Google Cloud project."""
    return bool(PROJECT)


def system_prompt(worker: dict, mode: str = ASK_MODE) -> str:
    return SYSTEM.format(worker=worker.get("name") or "the worker",
                         village=worker.get("village") or "her area", today=_today(),
                         mode_rules=MODE_RULES[mode], persona=persona.PERSONA, guardrails=persona.GUARDRAILS)


async def _all_turns(session):
    """session.receive() ends after each model turn; keep reading so the conversation continues."""
    while True:
        async for resp in session.receive():
            yield resp


ACTION_TIMEOUT_S = 6.0
MAX_ACTION_TEXT = 1500


def _trim(value):
    if isinstance(value, str):
        return value[:MAX_ACTION_TEXT]
    if isinstance(value, dict):
        return {k: _trim(v) for k, v in list(value.items())[:20]}
    if isinstance(value, list):
        return [_trim(v) for v in value[:20]]
    return value


async def _ask_browser(ws, pending: dict, action: str, payload: dict) -> dict:
    """Send one action to the worker's browser and wait for its answer. Never raises."""
    aid = uuid.uuid4().hex[:12]
    fut = asyncio.get_running_loop().create_future()
    pending[aid] = fut
    try:
        await ws.send_json({"type": "action", "id": aid, "name": action, "args": payload})
        res = await asyncio.wait_for(fut, ACTION_TIMEOUT_S)
    except asyncio.TimeoutError:
        return {"error": "the screen did not answer"}
    except Exception:
        return {"error": "the screen could not be reached"}
    finally:
        pending.pop(aid, None)
    return _trim(res) if isinstance(res, dict) else {"error": "the screen sent a bad answer"}


async def relay(ws: WebSocket, worker_id: str, mode: str = ASK_MODE) -> None:
    from google import genai
    from google.genai import types

    await ws.accept()
    worker = store.get_user(worker_id) or {}
    client = genai.Client(vertexai=True, project=PROJECT, location=LIVE_LOCATION)
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=system_prompt(worker, mode),
        tools=[types.Tool(function_declarations=declarations(mode))],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    tool_tasks: set[asyncio.Task] = set()
    pending_actions: dict[str, asyncio.Future] = {}
    try:
        async with client.aio.live.connect(model=LIVE_MODEL, config=config) as session:
            await ws.send_json({"type": "ready"})

            async def browser_to_gemini() -> None:
                while True:
                    msg = json.loads(await ws.receive_text())
                    if msg.get("type") == "audio":
                        await session.send_realtime_input(
                            audio=types.Blob(data=base64.b64decode(msg["data"]), mime_type="audio/pcm;rate=16000"))
                    elif msg.get("type") == "action_result":
                        fut = pending_actions.get(msg.get("id"))
                        if fut and not fut.done():
                            fut.set_result(msg.get("result") if isinstance(msg.get("result"), dict) else {})
                    elif msg.get("type") == "end":
                        return

            async def answer_tools(calls: list) -> None:
                responses = []
                for i, fc in enumerate(calls):
                    args = dict(fc.args or {})
                    if i >= MAX_TOOL_CALLS_PER_TURN:
                        result, ok, ms = {"error": "too many lookups in one turn"}, False, 0
                    else:
                        try:
                            result, ok, ms = await asyncio.wait_for(
                                asyncio.to_thread(run_tool, fc.name, args, worker_id, mode), TOOL_TIMEOUT_S)
                        except asyncio.TimeoutError:
                            result, ok, ms = {"error": "timeout"}, False, int(TOOL_TIMEOUT_S * 1000)
                        client_action = (_TOOLS.get(fc.name) or {}).get("client")
                        if ok and client_action:
                            payload = {**args, **{k: v for k, v in result.items() if k != "as_of"}}
                            result = await _ask_browser(ws, pending_actions, client_action, payload)
                            ok = "error" not in result
                    responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response=result))
                    if ok and "draft" in result:
                        await ws.send_json({"type": "draft", "draft": result["draft"]})
                    await ws.send_json({"type": "tool", "name": fc.name, "ok": ok, "ms": ms,
                                        "count": result.get("count")})
                # Every call gets an answer, even refused or timed-out ones, or the model waits forever.
                await session.send_tool_response(function_responses=responses)

            async def gemini_to_browser() -> None:
                lang = worker.get("language") or "en"
                heard, withheld = "", False  # what Bolti has said this turn; True once it gave away how she is built
                async for resp in _all_turns(session):
                    if resp.tool_call and resp.tool_call.function_calls:
                        # Run lookups in their own task so audio keeps flowing while they run.
                        t = asyncio.create_task(answer_tools(list(resp.tool_call.function_calls)))
                        tool_tasks.add(t)
                        t.add_done_callback(tool_tasks.discard)
                        continue
                    if resp.data and not withheld:
                        await ws.send_json({"type": "audio", "data": base64.b64encode(resp.data).decode()})
                    sc = resp.server_content
                    if not sc:
                        continue
                    if sc.interrupted:
                        heard, withheld = "", False
                        await ws.send_json({"type": "interrupted"})
                    if sc.input_transcription and sc.input_transcription.text:
                        await ws.send_json({"type": "transcript", "role": "user", "text": sc.input_transcription.text})
                    if sc.output_transcription and sc.output_transcription.text and not withheld:
                        heard += sc.output_transcription.text
                        if persona.leaks(heard):
                            # Second check after the prompt: the rest of this answer is dropped and a stock line shown.
                            withheld = True
                            log.warning("live guard: answer withheld worker=%s", worker_id)
                            await ws.send_json({"type": "guard", "text": persona.refusal(lang)})
                        else:
                            await ws.send_json({"type": "transcript", "role": "assistant", "text": sc.output_transcription.text})
                    if sc.turn_complete:
                        heard, withheld = "", False
                        await ws.send_json({"type": "turn_complete"})

            up = asyncio.create_task(browser_to_gemini())
            down = asyncio.create_task(gemini_to_browser())
            done, pending = await asyncio.wait({up, down}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                task.result()  # re-raises whichever side failed first
    except WebSocketDisconnect:
        pass
    except Exception as e:  # keep it short; the browser shows it
        log.warning("live session ended with error: %s", e)
        try:
            await ws.send_json({"type": "error", "message": str(e)[:200]})
        except Exception:
            pass
    finally:
        for t in tool_tasks:
            t.cancel()
        try:
            await ws.close()
        except Exception:
            pass
