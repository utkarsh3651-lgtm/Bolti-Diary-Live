"""Bolti Diary API + static web app. Runs with no keys; Gemini (Vertex AI) features switch on with GOOGLE_CLOUD_PROJECT."""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, fallback, ivr, live, reports, rules, seed, store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("bolti")
ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DEMO = os.environ.get("BOLTI_DEMO", "true").lower() != "false"
VERSION = "1.3.0"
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
    store.db()
    seed.seed()
    if not store.meta("secret"):
        store.set_meta("secret", secrets.token_hex(32))
    log.info("Bolti Diary %s ready. Gemini: %s (%s)", VERSION, "on" if agent.ENABLED else "off - offline fallbacks", agent.MODEL)
    yield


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
    sig = hmac.new(store.meta("secret").encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{user_id}.{sig}".encode()).decode()


def current_user(authorization: str = Header("")) -> dict:
    try:
        raw = base64.urlsafe_b64decode(authorization.removeprefix("Bearer ").strip().encode()).decode()
        user_id, sig = raw.rsplit(".", 1)
    except Exception:
        raise HTTPException(401, "Please sign in.")
    if not hmac.compare_digest(_sign(user_id), authorization.removeprefix("Bearer ").strip()):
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


def _lang(lang: str | None) -> str:
    return (lang or "en")[:2] if (lang or "en")[:2] in ("en", "hi", "mr") else "en"


# ------------------------------------------------------------------ public

@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": VERSION, "ai": agent.ENABLED, "model": agent.MODEL if agent.ENABLED else None,
            "agent": "Google ADK", "demo": DEMO,
            "time_model": {"min_per_entry": store.MIN_PER_ENTRY, "spoken_min_per_visit": store.SPOKEN_MIN_PER_VISIT},
            "phone_line": bool(os.environ.get("BOLTI_PHONE_NUMBER")), "phone_number": os.environ.get("BOLTI_PHONE_NUMBER") or None}


@app.get("/api/rules")
def get_rules() -> dict:
    return rules.RULES


@app.get("/api/login-options")
def login_options() -> list[dict]:
    return [{**u, "demo_pin": store.get_user(u["id"])["pin"] if DEMO else None} for u in store.list_users()]


class Login(BaseModel):
    user_id: str
    pin: str


@app.post("/api/login")
def login(body: Login) -> dict:
    user = store.get_user(body.user_id)
    if not user or not hmac.compare_digest(user["pin"], body.pin.strip()):
        raise HTTPException(401, "Wrong PIN.")
    return {"token": _sign(user["id"]), "user": {k: user[k] for k in ("id", "name", "role", "village", "language")}}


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
    risk = rules.evaluate_with_history(fields, store.bp_history(match["id"])) if match else rules.evaluate(fields)
    return {"fields": fields, "risk": risk, "source": "gemini",
            "match": {"id": match["id"], "name": match["name"], "current_months": match["current_months"],
                      "last_visit_at": match["last_visit_at"]} if match else None}


class MatchIn(BaseModel):
    name: Optional[str] = None
    name_latin: Optional[str] = None


@app.post("/api/match")
def match(body: MatchIn, user: dict = Depends(worker_only)) -> dict:
    m = store.find_beneficiary(user["id"], body.name, body.name_latin)
    return {"history": store.bp_history(m["id"])[-3:] if m else [], "match": {"id": m["id"], "name": m["name"], "current_months": m["current_months"],
                      "last_visit_at": m["last_visit_at"]} if m else None}


class VisitIn(BaseModel):
    client_id: str
    transcript: str = ""
    language: str = "en-IN"
    fields: dict
    beneficiary_id: Optional[str] = None
    recorded_at: Optional[str] = None
    source: str = "voice"


@app.post("/api/visits")
def save_visit(body: VisitIn, user: dict = Depends(worker_only)) -> dict:
    return _phones(store.save_visit(user["id"], body.model_dump()))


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
    return _phones(out)


@app.post("/api/visits/{vid}/restore")
def restore_visit(vid: str, user: dict = Depends(supervisor_only)) -> dict:
    out = store.restore_visit(vid, by=user["id"])
    if out is None:
        raise HTTPException(404, "Not found.")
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
        return _phones(store.update_alert(alert_id, body.status, user["id"], body.note[:300]))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/briefing")
async def briefing(lang: str = "en", user: dict = Depends(worker_only)) -> dict:
    lang = _lang(lang)
    facts = fallback.briefing_facts(user)
    text, source = None, "rules"
    if agent.ENABLED:
        try:
            text, source = await agent.briefing_text(facts, lang, user["id"]), "gemini"
        except Exception as e:
            log.warning("briefing failed: %s", e)
    return {"text": text or fallback.briefing_text(facts, lang), "facts": facts, "source": source,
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
    return {"answer": fallback.answer(q, lang, user["id"]), "source": "rules"}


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
    lang = _lang(lang)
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


@app.post("/api/demo/reset")
def demo_reset(user: dict = Depends(current_user)) -> dict:
    if not DEMO:
        raise HTTPException(403, "Demo reset is disabled.")
    secret = store.meta("secret")
    seed.seed(force=True)
    store.set_meta("secret", secret)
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
