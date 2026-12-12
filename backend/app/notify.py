"""Referral alert delivery to the family and the supervisor.

Providers (BOLTI_NOTIFY_PROVIDER):
  off     (default) nothing is sent; each attempt is recorded as "skipped" so the screen can say so.
  log     writes the message to the server log. For trying the flow with no account.
  twilio  sends WhatsApp and/or SMS through Twilio's REST API (standard library only, no extra package).
          Needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and a sender: TWILIO_WHATSAPP_FROM and/or TWILIO_SMS_FROM.
          BOLTI_NOTIFY_CHANNELS = whatsapp (default), sms, or "whatsapp,sms".

Rules that do not depend on the provider:
- The family is contacted only if the woman or child has a recorded consent (beneficiaries.consent_at).
- The supervisor is always told about a referral.
- Every attempt, sent or not, is written to the notifications table. A failure never breaks saving the visit.
- Messages carry the danger signs and what to do, never BP history or other readings beyond the reasons.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Callable

from . import store

log = logging.getLogger("bolti.notify")

PROVIDER = os.environ.get("BOLTI_NOTIFY_PROVIDER", "off").strip().lower()
CHANNELS = [c.strip() for c in os.environ.get("BOLTI_NOTIFY_CHANNELS", "whatsapp").split(",") if c.strip()]
PUBLIC_URL = os.environ.get("BOLTI_PUBLIC_URL", "").rstrip("/")
OVERRIDE_NUMBER = os.environ.get("ALERT_WHATSAPP_NUMBER", "").strip()

Sender = Callable[[str, str, str], None]  # (channel, to_number, text); raises on failure
_sender: Sender | None = None


def configure(provider: str | None = None, sender: Sender | None = None, channels: list[str] | None = None) -> None:
    """Change the provider at run time. Used by tests and by an admin who switches it on without a restart."""
    global PROVIDER, _sender, CHANNELS
    if provider is not None:
        PROVIDER = provider
    _sender = sender
    if channels is not None:
        CHANNELS = channels


FAMILY = {
    "en": "{name}: {reasons}. Please go to the PHC today. If it gets worse, call 108. Bring the Mother and Child Protection card. From {worker}, ASHA.",
    "hi": "{name}: {reasons}। कृपया आज ही पीएचसी जाएँ। हालत बिगड़े तो 108 पर कॉल करें। माँ-बच्चे का कार्ड साथ ले जाएँ। {worker}, आशा।",
    "mr": "{name}: {reasons}. कृपया आजच पीएचसीला जा. त्रास वाढल्यास 108 वर कॉल करा. माता-बाल संरक्षण कार्ड सोबत न्या. {worker}, आशा.",
    "bn": "{name}: {reasons}। অনুগ্রহ করে আজই পিএইচসি-তে যান। অবস্থা খারাপ হলে 108-এ ফোন করুন। মা ও শিশু সুরক্ষা কার্ড সঙ্গে নিন। {worker}, আশা।",
    "te": "{name}: {reasons}. దయచేసి ఈ రోజే పీహెచ్‌సీకి వెళ్లండి. పరిస్థితి విషమిస్తే 108కి కాల్ చేయండి. తల్లి-శిశు రక్షణ కార్డు తీసుకురండి. {worker}, ఆశా.",
}
SUPERVISOR = {
    "en": "Referral: {name} ({village}). {reasons}. Raised by {worker}.{link}",
    "hi": "रेफरल: {name} ({village})। {reasons}। {worker} ने दर्ज किया।{link}",
    "mr": "रेफरल: {name} ({village}). {reasons}. {worker} यांनी नोंदवले.{link}",
    "bn": "রেফারেল: {name} ({village})। {reasons}। {worker} নথিভুক্ত করেছেন।{link}",
    "te": "రిఫరల్: {name} ({village}). {reasons}. {worker} నమోదు చేశారు.{link}",
}


def _lang(code: str | None) -> str:
    c = (code or "en")[:2]
    return c if c in FAMILY else "en"


def _reasons(reasons: list[dict], lang: str) -> str:
    return "; ".join((r["text"].get(lang) or r["text"]["en"]) for r in reasons if r.get("level") == "refer")


def _to_number(number: str | None) -> str | None:
    return OVERRIDE_NUMBER or (number or None)


def _twilio_send(channel: str, to_number: str, text: str) -> None:
    sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    sender = os.environ.get("TWILIO_WHATSAPP_FROM" if channel == "whatsapp" else "TWILIO_SMS_FROM", "")
    if not sender:
        raise RuntimeError(f"no sender number set for {channel}")
    prefix = "whatsapp:" if channel == "whatsapp" else ""
    body = urllib.parse.urlencode({"To": prefix + to_number, "From": sender if sender.startswith(prefix) else prefix + sender, "Body": text}).encode()
    req = urllib.request.Request(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=body, method="POST")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Twilio answered {resp.status}")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("message", "")
        except Exception:
            pass
        raise RuntimeError(f"Twilio error {e.code}: {detail}"[:200])


def _deliver(channel: str, to_number: str, text: str) -> None:
    if _sender is not None:
        return _sender(channel, to_number, text)
    if PROVIDER == "log":
        log.info("NOTIFY %s to %s: %s", channel, to_number, text)
        return None
    if PROVIDER == "twilio":
        return _twilio_send(channel, to_number, text)
    raise RuntimeError("provider off")


def _record(alert_id: str, recipient: str, to_number: str | None, channel: str, status: str, error: str = "") -> None:
    with store._lock:
        store.db().execute(
            "INSERT INTO notifications (id,alert_id,recipient,to_number,channel,provider,status,error,at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("n_" + uuid.uuid4().hex[:10], alert_id, recipient, _mask(to_number), channel, PROVIDER if _sender is None else "custom",
             status, error[:200], store.iso()))
        store.db().commit()


def _mask(number: str | None) -> str | None:
    """Only the last 4 digits are kept in the log."""
    return ("•" * max(0, len(number) - 4) + number[-4:]) if number else None


def notify_alert(alert_id: str) -> list[dict]:
    """Send the family and supervisor messages for one referral. Returns the attempts. Never raises."""
    try:
        a = next((x for x in store.list_alerts() if x["id"] == alert_id), None)
        if not a or a["level"] != "refer":
            return []
        worker = store.get_user(a["worker_id"]) or {}
        sup = store.get_user(worker.get("supervisor_id") or "") or {}
        ben = store.get_beneficiary(a["beneficiary_id"]) or {}
        link = f" {PUBLIC_URL}/#/alerts" if PUBLIC_URL else ""
        attempts: list[dict] = []
        plan = []
        wl, sl = _lang(worker.get("language")), _lang(sup.get("language"))
        if ben.get("consent_at"):
            plan.append(("family", _to_number(a.get("beneficiary_phone")),
                         FAMILY[wl].format(name=a["beneficiary_name"], reasons=_reasons(a["reasons"], wl), worker=worker.get("name", ""))))
        else:
            _record(alert_id, "family", None, "-", "skipped", "no consent to contact the family")
            attempts.append({"recipient": "family", "status": "skipped", "error": "no consent to contact the family"})
        if sup:
            plan.append(("supervisor", _to_number(sup.get("phone")),
                         SUPERVISOR[sl].format(name=a["beneficiary_name"], village=a.get("village") or "", reasons=_reasons(a["reasons"], sl),
                                               worker=worker.get("name", ""), link=link)))
        for recipient, number, text in plan:
            for channel in CHANNELS:
                if not number:
                    _record(alert_id, recipient, None, channel, "skipped", "no phone number")
                    attempts.append({"recipient": recipient, "channel": channel, "status": "skipped", "error": "no phone number"})
                    continue
                try:
                    _deliver(channel, number, text)
                    _record(alert_id, recipient, number, channel, "sent")
                    attempts.append({"recipient": recipient, "channel": channel, "status": "sent"})
                except Exception as e:
                    status = "skipped" if str(e) == "provider off" else "failed"
                    _record(alert_id, recipient, number, channel, status, str(e))
                    attempts.append({"recipient": recipient, "channel": channel, "status": status, "error": str(e)[:200]})
        return attempts
    except Exception as e:  # saving a visit must never fail because a message could not be sent
        log.warning("notify_alert failed: %s", e)
        return []


def notify_pending(beneficiary_ids: list[str]) -> None:
    """Notify every active referral for these people that has no delivery record yet."""
    for a in store.list_alerts(None, "active"):
        if a["beneficiary_id"] in beneficiary_ids and a["level"] == "refer" and not list_for_alert(a["id"]):
            notify_alert(a["id"])


def list_for_alert(alert_id: str) -> list[dict]:
    return [dict(r) for r in store.db().execute(
        "SELECT recipient, channel, provider, status, error, at, to_number FROM notifications WHERE alert_id=? ORDER BY at, rowid", (alert_id,)).fetchall()]
