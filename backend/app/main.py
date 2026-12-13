"""Bolti Diary API + static web app. Runs with no keys; Gemini (Vertex AI) features switch on with GOOGLE_CLOUD_PROJECT."""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import asyncio
import json
import logging
import os
import secrets
import sqlite3
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import agent, childcare, fallback, ivr, live, notify, overview, reports, rules, security, seed, snapshot, store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("bolti")
ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DEMO = os.environ.get("BOLTI_DEMO", "true").lower() != "false"
VERSION = "1.4.0"
ALERT_PHONE = os.environ.get("ALERT_WHATSAPP_NUMBER", "").strip()


def _phones(obj):
    """In demos, route every contact number to ALERT_WHATSAPP_NUMBER so WhatsApp alerts can be tried."""
    if not ALERT_PHONE:
        return obj
    if isinstance(obj, list):
        return [_phones(x) for x in obj]
    if isinstance(obj, dict):
        return {k: (ALERT_PHONE if k.endswith("phone") and v else _phones(v)) for k, v in obj.items()}
    return obj



@asynccontextmanager
async def lifespan(_app):
    snapshot.restore_if_missing(store.DB_PATH)
    store.db()
    seed.seed()
    if not store.meta("secret"):
        store.set_meta("secret", secrets.token_hex(32))
    if not DEMO:
        weak = [u["id"] for u in store.list_users() if store.check_pin(u["id"], seed.DEMO_PINS.get(u["id"], "\0"))]
        if weak:
            log.error("BOLTI_DEMO is off but these accounts still use the demo PIN: %s. Change them with POST /api/me/pin.", ", ".join(weak))
    log.info("Bolti Diary %s ready. Gemini: %s (%s)", VERSION, "on" if agent.ENABLED else "off - offline fallbacks", agent.MODEL)
    snapshot.start(store.db, store._lock)
    yield
    snapshot.stop(store.db, store._lock)


app = FastAPI(title="Bolti Diary", version=VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "microphone=(self)")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ------------------------------------------------------------------ auth (role-based access)

def _sign(user_id: str) -> str:
    return security.sign_token(store.meta("secret"), user_id)


def _ip(request: Request | None) -> str:
    if request is None:
        return ""
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else ""))[:64]


def _audit(user: dict | None, action: str, target: str = "", detail: dict | None = None, request: Request | None = None) -> None:
    try:
        store.audit(user["id"] if user else None, user["role"] if user else None, action, target, detail, _ip(request))
    except Exception as e:  # the audit trail must never break the request it records
        log.warning("audit failed: %s", e)


def current_user(authorization: str = Header("")) -> dict:
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Please sign in.")
    user_id = security.read_token(store.meta("secret"), token)
    if not user_id:
        raise HTTPException(401, "Please sign in again.")
    user = store.get_user(user_id)
    if not user:
        raise HTTPException(401, "Unknown user.")
    store.touch_user(user_id)
    return user


def worker_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "worker":
        raise HTTPException(403, "This screen is for frontline workers.")
    return user


def supervisor_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "supervisor":
        raise HTTPException(403, "Supervisor access only.")
    return user


LANGS_SUPPORTED = ("en", "hi", "mr", "bn", "te")
LANGS_FALLBACK = ("en", "hi", "mr")  # languages the built-in (no-Gemini) texts are written in


def _lang(lang: str | None) -> str:
    return (lang or "en")[:2] if (lang or "en")[:2] in LANGS_SUPPORTED else "en"


def _fb_lang(lang: str) -> str:
    """The language for text written in advance (briefing, answers, HMIS labels): English where there is no translation."""
    return lang if lang in LANGS_FALLBACK else "en"


# ------------------------------------------------------------------ public

@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": VERSION, "ai": agent.ENABLED, "model": agent.MODEL if agent.ENABLED else None,
            "agent": "Google ADK", "demo": DEMO,
            "time_model": {"min_per_entry": store.MIN_PER_ENTRY, "spoken_min_per_visit": store.SPOKEN_MIN_PER_VISIT},
            "storage_snapshot": snapshot.enabled(), "alert_delivery": notify.PROVIDER,
            "phone_line": bool(os.environ.get("BOLTI_PHONE_NUMBER")), "phone_number": os.environ.get("BOLTI_PHONE_NUMBER") or None}


@app.get("/api/rules")
def get_rules() -> dict:
    return rules.RULES


@app.get("/api/login-options")
def login_options() -> list[dict]:
    # The demo PIN is shown only in demo mode, and only while the account still uses it.
    return [{**u, "demo_pin": seed.DEMO_PINS.get(u["id"]) if DEMO and store.check_pin(u["id"], seed.DEMO_PINS.get(u["id"], "")) else None}
            for u in store.list_users()]


class Login(BaseModel):
    user_id: str
    pin: str


@app.post("/api/login")
def login(body: Login, request: Request) -> dict:
    wait = security.locked_for(body.user_id)
    if wait:
        _audit(None, "login_locked", body.user_id, {"seconds": wait}, request)
        raise HTTPException(429, f"Too many wrong PINs. Try again in {max(1, wait // 60)} min.", headers={"Retry-After": str(wait)})
    user = store.get_user(body.user_id)
    if not user or not security.verify_pin(user["pin"], body.pin.strip()):
        security.record_failure(body.user_id)
        _audit(None, "login_failed", body.user_id, {}, request)
        raise HTTPException(401, "Wrong PIN.")
    security.clear_failures(body.user_id)
    _audit(user, "login", user["id"], {}, request)
    on_demo_pin = security.verify_pin(user["pin"], seed.DEMO_PINS.get(user["id"], "\0"))
    return {"token": _sign(user["id"]), "user": {k: user[k] for k in ("id", "name", "role", "village", "language")},
            "must_change_pin": bool(on_demo_pin and not DEMO)}


class PinChange(BaseModel):
    old_pin: str
    new_pin: str


@app.post("/api/me/pin")
def change_pin(body: PinChange, request: Request, user: dict = Depends(current_user)) -> dict:
    wait = security.locked_for(user["id"])
    if wait:
        raise HTTPException(429, "Too many wrong PINs. Try again later.")
    if not security.verify_pin(user["pin"], body.old_pin.strip()):
        security.record_failure(user["id"])
        raise HTTPException(401, "Wrong PIN.")
    new = body.new_pin.strip()
    if not security.valid_new_pin(new):
        raise HTTPException(400, "Use 4 to 6 digits that are not all the same or a straight run like 1234.")
    store.set_pin(user["id"], new)
    _audit(user, "pin_changed", user["id"], {}, request)
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(current_user)) -> dict:
    return {k: user[k] for k in ("id", "name", "role", "village", "language")}


# ------------------------------------------------------------------ worker

@app.get("/api/home")
def home(user: dict = Depends(worker_only)) -> dict:
    sup = store.get_user(user.get("supervisor_id") or "") or {}
    return _phones({"stats": store.worker_stats(user["id"]), "due": store.due_today(user["id"]),
            "supervisor": {"name": sup.get("name"), "phone": sup.get("phone"), "village": sup.get("village")} if sup else None,
            "alerts": store.list_alerts(user["id"], "active"), "recent": store.list_visits(user["id"], limit=8),
            "care_gaps": store.care_gaps(user["id"])})


@app.get("/api/beneficiaries")
def beneficiaries(user: dict = Depends(worker_only)) -> list[dict]:
    return _phones(store.list_beneficiaries(user["id"]))


@app.get("/api/beneficiaries/{bid}")
def beneficiary(bid: str, user: dict = Depends(current_user)) -> dict:
    b = store.get_beneficiary(bid)
    if not b or (user["role"] == "worker" and b["worker_id"] != user["id"]):
        raise HTTPException(404, "Not found.")
    b["care_gaps"] = next((g["gaps"] for g in store.care_gaps(b["worker_id"]) if g["beneficiary"]["id"] == bid), [])
    if user["role"] != "worker":
        _audit(user, "view_person", bid)
    return _phones(b)


class ExtractIn(BaseModel):
    transcript: str
    lang: str = "en"
    previous: Optional[dict] = None


@app.post("/api/extract")
async def extract(body: ExtractIn, user: dict = Depends(worker_only)) -> Any:
    text = body.transcript.strip()[:2000]
    if not text:
        raise HTTPException(400, "Say or type the visit first.")
    if not agent.ENABLED:
        return JSONResponse({"error": "Gemini is not configured.", "fallback": True}, status_code=503)
    try:
        fields = await agent.extract(text, _lang(body.lang), user["id"], body.previous)
    except Exception as e:  # network, quota, schema
        log.warning("extract failed: %s", e)
        return JSONResponse({"error": "Gemini extraction failed.", "fallback": True}, status_code=503)
    match = store.find_beneficiary(user["id"], fields.get("patient_name"), fields.get("patient_name_latin"))
    risk = (rules.evaluate_with_history(fields, store.bp_history(match["id"]), kind=match["kind"], age_months=match.get("age_months"))
            if match else rules.evaluate(fields))
    return {"fields": fields, "risk": risk, "source": "gemini",
            "match": {"id": match["id"], "name": match["name"], "current_months": match["current_months"],
                      "last_visit_at": match["last_visit_at"], "kind": match["kind"], "age_months": match.get("age_months")} if match else None}


class MatchIn(BaseModel):
    name: Optional[str] = None
    name_latin: Optional[str] = None


@app.post("/api/match")
def match(body: MatchIn, user: dict = Depends(worker_only)) -> dict:
    m = store.find_beneficiary(user["id"], body.name, body.name_latin)
    return {"history": store.bp_history(m["id"])[-3:] if m else [], "match": {"id": m["id"], "name": m["name"], "current_months": m["current_months"],
                      "last_visit_at": m["last_visit_at"], "kind": m["kind"], "age_months": m.get("age_months")} if m else None}


class VisitIn(BaseModel):
    client_id: str
    transcript: str = ""
    language: str = "en-IN"
    fields: dict
    beneficiary_id: Optional[str] = None
    recorded_at: Optional[str] = None
    source: str = "voice"

    @field_validator("recorded_at")
    @classmethod
    def _recorded_at(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("recorded_at must be an ISO date or time")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if dt > now + timedelta(days=1):
            raise ValueError("recorded_at cannot be in the future")
        if dt < now - timedelta(days=400):
            raise ValueError("recorded_at is more than 400 days ago")
        return dt.isoformat(timespec="seconds")


@app.post("/api/visits")
def save_visit(body: VisitIn, background: BackgroundTasks, user: dict = Depends(worker_only)) -> dict:
    out = store.save_visit(user["id"], body.model_dump())
    if not out.get("duplicate"):
        _audit(user, "visit_saved", out.get("id", ""), {"source": body.source, "risk": (out.get("risk") or {}).get("level")})
        if out.get("alert_id"):
            background.add_task(notify.notify_alert, out["alert_id"])
    return _phones(out)


@app.get("/api/visits")
def visits(user: dict = Depends(current_user)) -> list[dict]:
    return store.list_visits(user["id"] if user["role"] == "worker" else None)


class PersonIn(BaseModel):
    name: str = Field(..., max_length=80)
    kind: str
    address: Optional[str] = Field(None, max_length=160)
    pregnancy_months: Optional[float] = Field(None, ge=0.5, le=9.5)
    child_age_months: Optional[float] = Field(None, ge=0, le=60)
    force: bool = False  # True only after the worker says the similar name is a different person
    client_id: Optional[str] = Field(None, max_length=64)  # the phone's id for this change; a retry is applied once


@app.post("/api/beneficiaries", status_code=201)
def add_person(body: PersonIn, user: dict = Depends(worker_only)) -> dict:
    try:
        return store.add_beneficiary(user["id"], body.model_dump(), by=user["id"], force=body.force, client_id=body.client_id)
    except store.Duplicate as e:
        raise HTTPException(409, {"message": "similar names found",
                                  "similar": [{"id": b["id"], "name": b["name"], "village": b["village"]} for b in e.similar]})
    except ValueError as e:
        raise HTTPException(400, str(e))


class PersonPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    address: Optional[str] = Field(None, max_length=160)
    pregnancy_months: Optional[float] = Field(None, ge=0.5, le=9.5)
    child_age_months: Optional[float] = Field(None, ge=0, le=60)
    base: Optional[dict] = None  # the values this phone last saw; a moved-on record is refused
    client_id: Optional[str] = Field(None, max_length=64)


@app.patch("/api/beneficiaries/{bid}")
def edit_person(bid: str, body: PersonPatch, user: dict = Depends(worker_only)) -> dict:
    data = body.model_dump(exclude_unset=True)
    base, cid = data.pop("base", None), data.pop("client_id", None)
    try:
        out = store.update_beneficiary(user["id"], bid, data, by=user["id"], base=base, client_id=cid)
    except store.Conflict as e:
        raise HTTPException(409, {"message": "changed elsewhere", "conflicts": e.conflicts, "current": e.current})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if out is None:
        raise HTTPException(404, "Not found.")
    return out


class RemoveIn(BaseModel):
    reason: str
    client_id: Optional[str] = Field(None, max_length=64)


@app.post("/api/visits/{vid}/remove")
def remove_visit(vid: str, body: RemoveIn, user: dict = Depends(worker_only)) -> dict:
    try:
        out = store.remove_visit(user["id"], vid, body.reason, by=user["id"], client_id=body.client_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "visit_removed", vid, {"reason": body.reason})
    return _phones(out)


@app.post("/api/visits/{vid}/restore")
def restore_visit(vid: str, user: dict = Depends(supervisor_only)) -> dict:
    out = store.restore_visit(vid, by=user["id"])
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "visit_restored", vid)
    return _phones(out)


@app.get("/api/removals")
def removals(user: dict = Depends(supervisor_only)) -> list[dict]:
    return store.list_removed()


@app.get("/api/registers/{register}")
def register(register: str, format: str = "json", user: dict = Depends(current_user)) -> Any:
    if register not in store.REGISTERS:
        raise HTTPException(404, "Unknown register.")
    rows = store.list_register(register, user["id"] if user["role"] == "worker" else None)
    if format != "csv":
        return rows
    _audit(user, "export_register_csv", register, {"rows": len(rows)})
    buf = io.StringIO()
    keys = sorted({k for r in rows for k in r["data"]})
    w = csv.writer(buf)
    w.writerow(["date", "worker", *keys])
    for r in rows:
        w.writerow([r["created_at"][:16].replace("T", " "), r["worker_name"],
                    *[json.dumps(r["data"].get(k), ensure_ascii=False) if isinstance(r["data"].get(k), (list, dict))
                      else r["data"].get(k, "") for k in keys]])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="bolti-{register}-register.csv"'})


@app.get("/api/alerts")
def alerts(status: Optional[str] = None, user: dict = Depends(current_user)) -> list[dict]:
    return _phones(store.list_alerts(user["id"] if user["role"] == "worker" else None, status))


class AlertUpdate(BaseModel):
    status: str
    note: str = ""


@app.patch("/api/alerts/{alert_id}")
def update_alert(alert_id: str, body: AlertUpdate, user: dict = Depends(current_user)) -> dict:
    current = next((a for a in store.list_alerts() if a["id"] == alert_id), None)
    if not current or (user["role"] == "worker" and current["worker_id"] != user["id"]):
        raise HTTPException(404, "Not found.")
    if user["role"] == "worker" and body.status == "resolved":
        raise HTTPException(403, "Only a supervisor can close a referral.")
    try:
        out = store.update_alert(alert_id, body.status, user["id"], body.note[:300])
    except ValueError as e:
        raise HTTPException(400, str(e))
    _audit(user, "alert_" + body.status, alert_id)
    return _phones(out)


def _alert_for(alert_id: str, user: dict) -> dict:
    current = next((a for a in store.list_alerts() if a["id"] == alert_id), None)
    if not current or (user["role"] == "worker" and current["worker_id"] != user["id"]):
        raise HTTPException(404, "Not found.")
    return current


@app.get("/api/alerts/{alert_id}/notifications")
def alert_notifications(alert_id: str, user: dict = Depends(current_user)) -> list[dict]:
    _alert_for(alert_id, user)
    return notify.list_for_alert(alert_id)


@app.post("/api/alerts/{alert_id}/notify")
def resend_alert(alert_id: str, background: BackgroundTasks, user: dict = Depends(current_user)) -> dict:
    _alert_for(alert_id, user)
    background.add_task(notify.notify_alert, alert_id)
    _audit(user, "alert_resent", alert_id)
    return {"queued": True, "provider": notify.PROVIDER}


_brief_cache: dict[str, str] = {}   # Gemini briefings already written, keyed by worker, language and the day's facts
_brief_tasks: dict[str, "asyncio.Task"] = {}
BRIEF_WAIT_SECONDS = float(os.environ.get("BOLTI_BRIEFING_WAIT", "2.5"))


async def _write_briefing(key: str, facts: dict, lang: str, worker_id: str) -> None:
    try:
        _brief_cache[key] = await agent.briefing_text(facts, lang, worker_id)
        while len(_brief_cache) > 200:
            _brief_cache.pop(next(iter(_brief_cache)))
    except Exception as e:
        log.warning("briefing failed: %s", e)
    finally:
        _brief_tasks.pop(key, None)


@app.get("/api/briefing")
async def briefing(lang: str = "en", user: dict = Depends(worker_only)) -> dict:
    """The day's summary. Never keeps the worker waiting: the rule-written text is ready at once, and Gemini's nicer
    version is used if it is cached or arrives within a couple of seconds. If it is late it keeps working in the
    background, so the next open is instant."""
    lang = _lang(lang)
    facts = fallback.briefing_facts(user)
    text, source = None, "rules"
    if agent.ENABLED:
        key = f"{user['id']}|{lang}|{json.dumps(facts, sort_keys=True, ensure_ascii=False, default=str)}"
        text = _brief_cache.get(key)
        if text is None:
            task = _brief_tasks.get(key) or _brief_tasks.setdefault(key, asyncio.ensure_future(_write_briefing(key, facts, lang, user["id"])))
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=BRIEF_WAIT_SECONDS)
            except asyncio.TimeoutError:
                pass
            text = _brief_cache.get(key)
        if text:
            source = "gemini"
    return {"text": text or fallback.briefing_text(facts, _fb_lang(lang)), "facts": facts, "source": source,
            "due": store.due_today(user["id"]), "alerts": store.list_alerts(user["id"], "active")}


class AskIn(BaseModel):
    question: str
    lang: str = "en"


@app.post("/api/ask")
async def ask(body: AskIn, user: dict = Depends(worker_only)) -> dict:
    q, lang = body.question.strip()[:500], _lang(body.lang)
    if not q:
        raise HTTPException(400, "Ask a question first.")
    if agent.ENABLED:
        try:
            return {"answer": await agent.ask(q, lang, user["id"]), "source": "gemini"}
        except Exception as e:
            log.warning("ask failed: %s", e)
    return {"answer": fallback.answer(q, _fb_lang(lang), user["id"]), "source": "rules"}


PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif")
PHOTO_FIELDS = ("patient_name", "patient_name_latin", "beneficiary_type", "pregnancy_months", "systolic", "diastolic",
                "weight_kg", "hemoglobin", "muac_cm", "child_age_months", "symptoms", "medicines", "notes")


@app.post("/api/import/photo")
async def import_photo(image: UploadFile = File(...), lang: str = Form("en"), user: dict = Depends(worker_only)) -> dict:
    """Read a photo of a paper register page into draft visits. Nothing is saved: the worker checks each row and taps Save.
    The photo itself is not stored."""
    if not agent.ENABLED:
        raise HTTPException(503, "Gemini is not configured.")
    if (image.content_type or "") not in PHOTO_TYPES:
        raise HTTPException(415, "Send a JPEG, PNG, WebP or HEIC photo.")
    data = await image.read()
    if len(data) > 8_000_000:
        raise HTTPException(413, "The photo is too large.")
    try:
        page = await agent.read_register_photo(data, image.content_type, _lang(lang))
    except Exception as e:
        log.warning("photo import failed: %s", e)
        raise HTTPException(502, "Could not read the photo. Try a clearer, well-lit photo of one page.")
    rows = []
    for i, r in enumerate((page.get("rows") or [])[:40]):
        fields = {k: r[k] for k in PHOTO_FIELDS if r.get(k) not in (None, [], "")}
        m = store.find_beneficiary(user["id"], fields.get("patient_name"), fields.get("patient_name_latin"))
        rows.append({"index": i, "row_text": r.get("row_text", ""), "date": r.get("date"), "confidence": r.get("confidence", "low"),
                     "fields": fields, "risk": rules.evaluate(fields),
                     "match": {"id": m["id"], "name": m["name"]} if m else None})
    _audit(user, "photo_imported", "", {"rows": len(rows)})
    return {"rows": rows, "note": page.get("page_note"), "source": "gemini"}


@app.post("/api/transcribe")
async def transcribe(audio: UploadFile = File(...), lang: str = Form("en"), user: dict = Depends(worker_only)) -> dict:
    if not agent.ENABLED:
        raise HTTPException(503, "Gemini is not configured.")
    data = await audio.read()
    if len(data) > 8_000_000:
        raise HTTPException(413, "Recording is too long.")
    try:
        return {"text": await agent.transcribe(data, audio.content_type or "audio/webm", _lang(lang))}
    except Exception as e:
        log.warning("transcribe failed: %s", e)
        raise HTTPException(502, "Could not transcribe. Please try again or type.")


class TtsIn(BaseModel):
    text: str
    lang: str = "en"


@app.post("/api/tts")
async def tts(body: TtsIn, user: dict = Depends(current_user)) -> Response:
    if not agent.ENABLED:
        raise HTTPException(503, "Gemini is not configured.")
    try:
        audio = await agent.tts(body.text.strip()[:600], _lang(body.lang))
    except Exception as e:
        log.warning("tts failed: %s", e)
        raise HTTPException(502, "Speech is unavailable.")
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ official formats

@app.get("/api/reports/hmis")
def hmis(month: Optional[str] = None, format: str = "json", lang: str = "en", user: dict = Depends(current_user)) -> Any:
    rep = reports.hmis_month(user["id"] if user["role"] == "worker" else None, month)
    if format != "csv":
        return rep
    lang = _fb_lang(_lang(lang))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["HMIS-style monthly summary", rep["month"], "Bolti Diary", user["name"], user.get("village") or ""])
    w.writerow(["Section", "Data item", "Value"])
    for it in rep["items"]:
        w.writerow([it["section_label"], it["label"][lang].strip(), it["value"]])
    w.writerow([])
    w.writerow(["Note", rep["note"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="bolti-hmis-{rep["month"]}.csv"'})


# ------------------------------------------------------------------ phone-call mode (basic phones)

class SimTurn(BaseModel):
    session: Optional[str] = None
    digits: Optional[str] = None
    speech: Optional[str] = None


@app.post("/api/ivr/sim")
async def ivr_sim(body: SimTurn) -> dict:
    """In-app phone simulator: the same call flow as the phone line, as JSON."""
    if not DEMO:
        raise HTTPException(403, "The phone simulator is only available in demo mode.")
    sid = body.session if body.session and body.session in ivr.SESSIONS else ivr.new_session()
    out = await ivr.step(sid, (body.digits or "")[:8], (body.speech or "")[:2000])
    return {"session": sid, **out}


class SimTts(BaseModel):
    session: str
    text: str
    lang: str = "hi"


@app.post("/api/ivr/sim/tts")
async def ivr_sim_tts(body: SimTts) -> Response:
    if not DEMO or body.session not in ivr.SESSIONS or not agent.ENABLED:
        raise HTTPException(404, "Not available.")
    try:
        audio = await agent.tts(body.text.strip()[:600], _lang(body.lang))
    except Exception as e:
        log.warning("sim tts failed: %s", e)
        raise HTTPException(502, "Speech is unavailable.")
    return Response(audio, media_type="audio/wav")


def _twilio_ok(request: Request, form: dict) -> bool:
    token = os.environ.get("TWILIO_AUTH_TOKEN")
    if not token:
        return True
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    url = f"{proto}://{request.headers.get('host', request.url.netloc)}{request.url.path}"
    if request.url.query:
        url += "?" + request.url.query
    data = url + "".join(k + form[k] for k in sorted(form))
    sig = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(sig, request.headers.get("x-twilio-signature", ""))


VOICE = {"en": "Polly.Aditi", "hi": "Polly.Aditi", "mr": "Google.mr-IN-Standard-A"}


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


@app.post("/api/ivr/twilio")
async def ivr_twilio(request: Request) -> Response:
    """Webhook for a Twilio voice number. Point the number's 'A call comes in' URL here."""
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not _twilio_ok(request, form):
        raise HTTPException(403, "Bad signature.")
    sid = "tw_" + form.get("CallSid", "")[:64]
    out = await ivr.step(sid, form.get("Digits"), form.get("SpeechResult"), caller=None if DEMO else form.get("From"))
    lang, loc = out["lang"], out["locale"]
    says = "".join(f'<Say language="{"en-IN" if i == 1 and out["stage"] == "pin" else loc}" voice="{VOICE[lang]}">{_xml(x)}</Say>'
                   for i, x in enumerate(out["say"]))
    if out["expect"] == "hangup":
        ivr.SESSIONS.pop(sid, None)
        twiml = f"<Response>{says}<Hangup/></Response>"
    else:
        inp = {"dtmf": "dtmf", "speech": "speech", "both": "dtmf speech"}[out["expect"]]
        twiml = (f'<Response><Gather input="{inp}" numDigits="{out["num_digits"]}" language="{loc}" speechTimeout="auto" '
                 f'timeout="8" action="/api/ivr/twilio" method="POST">{says}</Gather>'
                 f'<Redirect method="POST">/api/ivr/twilio</Redirect></Response>')
    return Response('<?xml version="1.0" encoding="UTF-8"?>' + twiml, media_type="application/xml")


# ------------------------------------------------------------------ supervisor

@app.get("/api/supervisor")
def supervisor(user: dict = Depends(supervisor_only)) -> dict:
    workers = _phones([{**w, "stats": store.worker_stats(w["id"])} for w in store.list_users("worker")])
    alerts = _phones(store.list_alerts())
    return {"workers": workers, "alerts": alerts, "insights": store.insights(),
            "totals": {"open": sum(a["status"] == "open" for a in alerts),
                       "in_progress": sum(a["status"] in ("contacted", "referred") for a in alerts),
                       "resolved": sum(a["status"] == "resolved" for a in alerts),
                       "visits_today": sum(w["stats"]["visits_today"] for w in workers)}}


# ------------------------------------------------------------------ children and postnatal care

@app.get("/api/schedule/vaccines")
def vaccine_schedule() -> dict:
    return childcare.SCHEDULE


class VaccineIn(BaseModel):
    code: str
    given_on: Optional[str] = None


@app.post("/api/beneficiaries/{bid}/vaccinations")
def give_vaccine(bid: str, body: VaccineIn, user: dict = Depends(worker_only)) -> dict:
    try:
        out = store.record_vaccination(user["id"], bid, body.code, body.given_on, by=user["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "vaccine_given", bid, {"code": body.code})
    return _phones(out)


@app.delete("/api/beneficiaries/{bid}/vaccinations/{code}")
def undo_vaccine(bid: str, code: str, user: dict = Depends(worker_only)) -> dict:
    out = store.undo_vaccination(user["id"], bid, code, by=user["id"])
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "vaccine_undone", bid, {"code": code})
    return _phones(out)


class DeliveryIn(BaseModel):
    outcome: str
    delivered_on: Optional[str] = None
    place: str = "institution"
    baby_name: Optional[str] = Field(None, max_length=80)
    baby_sex: Optional[str] = None
    birth_weight_kg: Optional[float] = None
    mother_symptoms: list[str] = []
    baby_symptoms: list[str] = []
    birth_doses_given: bool = False


@app.post("/api/beneficiaries/{bid}/delivery")
def record_delivery(bid: str, body: DeliveryIn, background: BackgroundTasks, user: dict = Depends(worker_only)) -> dict:
    try:
        out = store.record_delivery(user["id"], bid, body.model_dump(), by=user["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "delivery_recorded", bid, {"outcome": body.outcome})
    background.add_task(notify.notify_pending, [bid, (out.get("baby") or {}).get("id", "")])
    return _phones(out)


# ------------------------------------------------------------------ privacy and audit

class ConsentIn(BaseModel):
    given: bool = True


@app.post("/api/beneficiaries/{bid}/consent")
def consent(bid: str, body: ConsentIn, user: dict = Depends(worker_only)) -> dict:
    out = store.set_consent(user["id"], bid, body.given, by=user["id"])
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "consent_given" if body.given else "consent_withdrawn", bid)
    return _phones(out)


@app.get("/api/beneficiaries/{bid}/export")
def export_person(bid: str, user: dict = Depends(worker_only)) -> Response:
    data = store.export_beneficiary(user["id"], bid)
    if data is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "person_exported", bid)
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="bolti-{bid}-records.json"'})


class ArchiveIn(BaseModel):
    client_id: Optional[str] = Field(None, max_length=64)


@app.post("/api/beneficiaries/{bid}/archive")
def archive_person(bid: str, body: ArchiveIn, user: dict = Depends(worker_only)) -> dict:
    """Hide a person from every list. Nothing is deleted; /restore brings her back."""
    out = store.archive_beneficiary(user["id"], bid, by=user["id"], client_id=body.client_id)
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "person_archived", bid, {})
    return {"ok": True, "id": bid}


@app.post("/api/beneficiaries/{bid}/restore")
def restore_person(bid: str, user: dict = Depends(worker_only)) -> dict:
    out = store.restore_beneficiary(user["id"], bid, by=user["id"])
    if out is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "person_restored", bid, {})
    return {"ok": True, "id": bid}


@app.delete("/api/beneficiaries/{bid}")
def erase_person(bid: str, confirm: str = "", user: dict = Depends(worker_only)) -> dict:
    """Permanently erase one person and every record linked to her. Needs ?confirm=erase."""
    if confirm != "erase":
        raise HTTPException(400, "Add ?confirm=erase to permanently delete this person and all her records.")
    counts = store.erase_beneficiary(user["id"], bid)
    if counts is None:
        raise HTTPException(404, "Not found.")
    _audit(user, "person_erased", bid, counts)  # the audit line keeps ids and counts only, never her name
    return {"ok": True, "erased": counts}


@app.get("/api/audit")
def audit_log(limit: int = 200, actor: Optional[str] = None, action: Optional[str] = None,
              user: dict = Depends(supervisor_only)) -> list[dict]:
    return store.list_audit(limit, actor, action)


@app.get("/api/supervisor/villages")
def supervisor_villages(user: dict = Depends(supervisor_only)) -> list[dict]:
    return overview.villages()


@app.get("/api/supervisor/digest")
def supervisor_digest(lang: str = "en", days: int = 7, user: dict = Depends(supervisor_only)) -> dict:
    return overview.digest(_lang(lang), max(1, min(days, 31)))


@app.get("/api/admin/backup")
def backup(user: dict = Depends(supervisor_only)) -> Response:
    """A consistent copy of the whole register database. Holds every record: supervisor only, and every download is logged."""
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        with store._lock:
            dest = sqlite3.connect(tmp)
            try:
                store.db().backup(dest)
            finally:
                dest.close()
        data = Path(tmp).read_bytes()
    finally:
        os.unlink(tmp)
    _audit(user, "backup_downloaded", "", {"bytes": len(data)})
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="bolti-backup.db"'})


@app.post("/api/demo/reset")
def demo_reset(user: dict = Depends(current_user)) -> dict:
    if not DEMO:
        raise HTTPException(403, "Demo reset is disabled.")
    secret = store.meta("secret")
    seed.seed(force=True)
    store.set_meta("secret", secret)
    security.reset_all()
    _audit(user, "demo_reset")
    return {"ok": True}


# ------------------------------------------------------------------ static

@app.websocket("/api/live")
async def live_socket(ws: WebSocket, token: str = "", mode: str = "ask") -> None:
    # Browsers cannot set an Authorization header on a WebSocket, so the session token rides in
    # the query string. Demo-only: move to a short-lived ticket before a real deployment.
    try:
        user = current_user(f"Bearer {token}")
    except HTTPException:
        await ws.close(code=4401)
        return
    if user["role"] != "worker":
        await ws.close(code=4403)
        return
    if not live.enabled():
        await ws.close(code=4503)
        return
    # "record" adds the write tools (propose only); "ask" stays read-only.
    await live.relay(ws, user["id"], mode if mode in ("ask", "record") else "ask")


@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(WEB / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


app.mount("/shared", StaticFiles(directory=ROOT / "shared"), name="shared")
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
