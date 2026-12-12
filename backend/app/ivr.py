"""Phone-call mode: a worker with a basic (non-smart) phone calls a number and speaks the visit.

A provider-neutral state machine. Each turn takes the caller's keypad digits or recognised speech and
returns what to say next and what kind of input to wait for. Two adapters use it:
  * /api/ivr/twilio – TwiML for a Twilio voice number (speech recognised by the carrier in hi-IN / mr-IN / en-IN)
  * /api/ivr/sim    – JSON for the in-app phone simulator, so the flow can be tried without a phone number
Same steps as the app: PIN → speak the visit → read-back → press 1 / say "haan" to save → registers + referral.
Nothing is saved until the worker confirms.
"""
from __future__ import annotations

import re
import time
import uuid
import asyncio
from typing import Any

from . import agent, notify, rules, store

SESSIONS: dict[str, dict] = {}
TTL = 30 * 60
MAX_SESSIONS = 500
LOCALE = {"en": "en-IN", "hi": "hi-IN", "mr": "mr-IN"}

T = {
    "welcome": {"en": "Welcome to Bolti Diary. Please enter your 4-digit PIN.",
                "hi": "नमस्ते, बोलती डायरी में आपका स्वागत है। अपना चार अंकों का पिन दबाएँ।",
                "mr": "नमस्कार, बोलती डायरीमध्ये स्वागत आहे. तुमचा चार अंकी पिन दाबा."},
    "bad_pin": {"en": "That PIN is not right. Please enter it again.", "hi": "यह पिन सही नहीं है। फिर से दबाएँ।",
                "mr": "हा पिन चुकीचा आहे. पुन्हा दाबा."},
    "hello": {"en": "Hello {name}.", "hi": "नमस्ते {name} जी।", "mr": "नमस्कार {name} ताई."},
    "prompt": {"en": "Tell me about the visit. For example: Sunita, seven months pregnant, BP 140 by 95, gave iron tablets.",
               "hi": "भेंट के बारे में बताइए। जैसे: सुनीता, सात महीने, बीपी 140 बटा 95, आयरन की गोली दी।",
               "mr": "भेटीबद्दल सांगा. उदाहरण: सुनीता, सात महिने, बीपी 140 बाय 95, लोहाच्या गोळ्या दिल्या."},
    "didnt_hear": {"en": "I did not hear anything. Please speak again.", "hi": "कुछ सुनाई नहीं दिया। कृपया फिर से बोलिए।",
                   "mr": "काही ऐकू आले नाही. कृपया पुन्हा बोला."},
    "you_said": {"en": "I noted:", "hi": "मैंने लिखा:", "mr": "मी लिहिले:"},
    "name": {"en": "{v}", "hi": "{v}", "mr": "{v}"},
    "months": {"en": "{v} months pregnant", "hi": "{v} महीने की गर्भवती", "mr": "{v} महिन्यांची गर्भवती"},
    "child_age": {"en": "child {v} months old", "hi": "बच्चा {v} महीने का", "mr": "बाळ {v} महिन्यांचे"},
    "bp": {"en": "BP {s} by {d}", "hi": "बीपी {s} बटा {d}", "mr": "बीपी {s} बाय {d}"},
    "weight": {"en": "weight {v} kilo", "hi": "वज़न {v} किलो", "mr": "वजन {v} किलो"},
    "hb": {"en": "haemoglobin {v}", "hi": "हीमोग्लोबिन {v}", "mr": "हिमोग्लोबिन {v}"},
    "muac": {"en": "arm {v} centimetres", "hi": "बाँह {v} सेंटीमीटर", "mr": "दंड {v} सेंटीमीटर"},
    "symptoms": {"en": "problems: {v}", "hi": "तकलीफ़: {v}", "mr": "त्रास: {v}"},
    "no_symptoms": {"en": "no danger signs said", "hi": "कोई तकलीफ़ नहीं बताई", "mr": "कोणताही त्रास सांगितला नाही"},
    "meds": {"en": "gave {v}", "hi": "दिया: {v}", "mr": "दिले: {v}"},
    "missing_bp": {"en": "BP was not said.", "hi": "बीपी नहीं बताया।", "mr": "बीपी सांगितला नाही."},
    "refer": {"en": "Danger sign. She must go to the PHC today.", "hi": "खतरे का लक्षण। आज ही PHC भेजना है।",
              "mr": "धोक्याचे लक्षण. आजच PHC ला पाठवायचे आहे."},
    "watch": {"en": "Keep an eye on this at the next visit.", "hi": "अगली भेंट में इस पर ध्यान दें।",
              "mr": "पुढच्या भेटीत याकडे लक्ष द्या."},
    "confirm": {"en": "Press 1 or say yes to save. Press 2 to say it again. Or speak to correct it.",
                "hi": "सेव करने के लिए 1 दबाएँ या हाँ बोलें। दोबारा बोलने के लिए 2 दबाएँ। या सुधार बोलें।",
                "mr": "जतन करण्यासाठी 1 दाबा किंवा हो म्हणा. पुन्हा सांगण्यासाठी 2 दाबा. किंवा दुरुस्ती सांगा."},
    "saved": {"en": "Saved. {n} registers filled.", "hi": "सेव हो गया। {n} रजिस्टर भरे गए।", "mr": "जतन झाले. {n} रजिस्टर भरले."},
    "alerted": {"en": "{name} must reach the PHC today. Your supervisor has been alerted.",
                "hi": "{name} को आज ही PHC पहुँचना है। सुपरवाइज़र को सूचना भेज दी गई है।",
                "mr": "{name} यांना आजच PHC ला पोहोचायचे आहे. पर्यवेक्षकांना कळवले आहे."},
    "next": {"en": "Press 1 to record another visit, or hang up.", "hi": "एक और भेंट दर्ज करने के लिए 1 दबाएँ, या फ़ोन रख दें।",
             "mr": "आणखी भेट नोंदवण्यासाठी 1 दाबा, किंवा फोन ठेवा."},
    "bye": {"en": "Thank you. Goodbye.", "hi": "धन्यवाद। नमस्ते।", "mr": "धन्यवाद. नमस्कार."},
    "no_ai": {"en": "Voice understanding is not switched on for this server. Please use the app.",
              "hi": "इस सर्वर पर आवाज़ समझने की सुविधा चालू नहीं है। कृपया ऐप का उपयोग करें।",
              "mr": "या सर्व्हरवर आवाज समजण्याची सुविधा सुरू नाही. कृपया ॲप वापरा."},
    "error": {"en": "Sorry, I could not understand that. Please say it again.", "hi": "माफ़ कीजिए, समझ नहीं आया। फिर से बोलिए।",
              "mr": "माफ करा, समजले नाही. पुन्हा सांगा."},
}
MEDS = {"Iron (IFA) tablets": {"hi": "आयरन की गोली", "mr": "लोहाच्या गोळ्या", "en": "iron tablets"},
        "Calcium tablets": {"hi": "कैल्शियम की गोली", "mr": "कॅल्शियमच्या गोळ्या", "en": "calcium tablets"}}
YES = re.compile(r"^(yes|yeah|ya|haan|han|ha|ho|hoy|ok|okay|save|theek|thik|sahi|barobar|हाँ|हां|हा|हो|होय|ठीक|सही|जी|बरोबर|सेव)"
                 r"( (hai|है|आहे|ji|जी|save|सेव|करो|करा|it|kar do|कर दो))*$", re.I)
NO = re.compile(r"^(no|nahi|nahin|nope|नहीं|नही|नाही|नको|गलत|चूक|galat)( (hai|है|ji|जी))*$", re.I)


def _clean(x: str) -> str:
    return re.sub(r"[.,!?।]", "", x.lower()).strip()


def t(key: str, lang: str, **kw: Any) -> str:
    s = T[key].get(lang) or T[key]["en"]
    return s.format(**kw)


def _prune() -> None:
    cutoff = time.time() - TTL
    for k in [k for k, v in SESSIONS.items() if v["at"] < cutoff]:
        SESSIONS.pop(k, None)
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.pop(next(iter(SESSIONS)))


def new_session() -> str:
    _prune()
    sid = "sim_" + uuid.uuid4().hex
    SESSIONS[sid] = {"stage": "pin", "lang": "hi", "worker_id": None, "draft": None, "tries": 0, "at": time.time()}
    return sid


def readback(fields: dict, risk: dict, name: str | None, lang: str) -> str:
    f, parts = fields, []
    if name:
        parts.append(name)
    if f.get("pregnancy_months"):
        parts.append(t("months", lang, v=f["pregnancy_months"]))
    if f.get("child_age_months"):
        parts.append(t("child_age", lang, v=f["child_age_months"]))
    if f.get("systolic"):
        parts.append(t("bp", lang, s=f["systolic"], d=f.get("diastolic") or ""))
    if f.get("weight_kg"):
        parts.append(t("weight", lang, v=f["weight_kg"]))
    if f.get("hemoglobin"):
        parts.append(t("hb", lang, v=f["hemoglobin"]))
    if f.get("muac_cm"):
        parts.append(t("muac", lang, v=f["muac_cm"]))
    labels = rules.RULES["symptom_codes"]
    sy = [(labels.get(c) or labels["other"]).get(lang) or (labels.get(c) or labels["other"])["en"] for c in f.get("symptoms") or []]
    parts.append(t("symptoms", lang, v=", ".join(sy)) if sy else t("no_symptoms", lang))
    meds = [f"{m['quantity']} " * bool(m.get("quantity")) + (MEDS.get(m.get("name"), {}).get(lang) or m.get("name") or "")
            for m in f.get("medicines") or []]
    if meds:
        parts.append(t("meds", lang, v=", ".join(meds)))
    text = t("you_said", lang) + " " + ", ".join(parts) + ("।" if lang == "hi" else ".")
    if f.get("beneficiary_type") == "pregnant" and not f.get("systolic"):
        text += " " + t("missing_bp", lang)
    if risk["level"] == "refer":
        text += " " + t("refer", lang)
    elif risk["level"] == "watch":
        text += " " + t("watch", lang)
    return text


def _out(s: dict, say: list[str], expect: str, digits: int = 1) -> dict:
    return {"say": say, "lang": s["lang"], "locale": LOCALE[s["lang"]], "expect": expect, "num_digits": digits, "stage": s["stage"]}


async def step(sid: str, digits: str | None = None, speech: str | None = None, caller: str | None = None) -> dict:
    """One turn of the call. expect: 'dtmf' (keypad), 'speech', 'both' or 'hangup'."""
    _prune()
    s = SESSIONS.get(sid)
    if s is None:
        s = SESSIONS[sid] = {"stage": "pin", "lang": "hi", "worker_id": None, "draft": None, "tries": 0, "at": time.time()}
    s["at"] = time.time()
    digits = (digits or "").strip()
    speech = (speech or "").strip()

    if s["stage"] == "pin":
        if not digits:
            return _out(s, [t("welcome", "hi"), t("welcome", "en")], "dtmf", 4)
        def norm(p: str | None) -> str:
            return re.sub(r"\D", "", p or "")[-10:]
        # A real line checks the caller's number too; demo numbers are shared, so only the PIN is checked there.
        workers = [u for u in store.list_users("worker") if not caller or norm(u.get("phone")) == norm(caller)]
        worker = next((u for u in workers if store.check_pin(u["id"], digits[:4])), None)
        if not worker:
            s["tries"] += 1
            if s["tries"] >= 3:
                s["stage"] = "done"
                return _out(s, [t("bye", s["lang"])], "hangup")
            return _out(s, [t("bad_pin", s["lang"])], "dtmf", 4)
        s.update(worker_id=worker["id"], lang=(worker.get("language") or "hi")[:2], stage="visit", tries=0)
        if s["lang"] not in LOCALE:
            s["lang"] = "en"
        if not agent.ENABLED:
            s["stage"] = "done"
            return _out(s, [t("no_ai", s["lang"])], "hangup")
        return _out(s, [t("hello", s["lang"], name=worker["name"].split()[0]), t("prompt", s["lang"])], "speech")

    if s["stage"] == "visit":
        if not speech:
            s["tries"] += 1
            if s["tries"] >= 3:
                s["stage"] = "done"
                return _out(s, [t("bye", s["lang"])], "hangup")
            return _out(s, [t("didnt_hear", s["lang"])], "speech")
        return await _understand(s, speech, previous=None)

    if s["stage"] == "confirm":
        d = s["draft"]
        if digits.startswith("1") or (speech and YES.match(_clean(speech))):
            visit = store.save_visit(s["worker_id"], {
                "client_id": "call_" + uuid.uuid4().hex[:12], "transcript": d["transcript"], "language": LOCALE[s["lang"]],
                "fields": d["fields"], "beneficiary_id": d.get("beneficiary_id"), "source": "phone-call"})
            if visit.get("alert_id"):
                await asyncio.to_thread(notify.notify_alert, visit["alert_id"])
            s.update(stage="next", draft=None, tries=0)
            say = [t("saved", s["lang"], n=len(visit.get("registers") or []))]
            if (visit.get("risk") or {}).get("level") == "refer":
                say.append(t("alerted", s["lang"], name=visit.get("beneficiary_name") or ""))
            say.append(t("next", s["lang"]))
            return {**_out(s, say, "dtmf"), "saved": {"visit_id": visit.get("id"), "registers": visit.get("registers"),
                                                      "minutes_saved": visit.get("minutes_saved"), "risk": (visit.get("risk") or {}).get("level")}}
        if digits.startswith("2") or (speech and NO.match(_clean(speech))):
            s.update(stage="visit", draft=None, tries=0)
            return _out(s, [t("prompt", s["lang"])], "speech")
        if speech:
            return await _understand(s, speech, previous=d)
        return _out(s, [d["readback"], t("confirm", s["lang"])], "both")

    if s["stage"] == "next":
        if digits.startswith("1"):
            s.update(stage="visit", tries=0)
            return _out(s, [t("prompt", s["lang"])], "speech")
        s["stage"] = "done"
        return _out(s, [t("bye", s["lang"])], "hangup")

    return _out(s, [t("bye", s["lang"])], "hangup")


async def _understand(s: dict, speech: str, previous: dict | None) -> dict:
    try:
        fields = await agent.extract(speech[:2000], s["lang"], s["worker_id"], previous["fields"] if previous else None)
    except Exception:
        return _out(s, [t("error", s["lang"])], "speech")
    match = store.find_beneficiary(s["worker_id"], fields.get("patient_name"), fields.get("patient_name_latin"))
    risk = rules.evaluate_with_history(fields, store.bp_history(match["id"])) if match else rules.evaluate(fields)
    name = (match or {}).get("name") or fields.get("patient_name")
    transcript = f"{previous['transcript']} / {speech}" if previous else speech
    rb = readback(fields, risk, name, s["lang"])
    s.update(stage="confirm", tries=0, draft={"fields": fields, "risk": risk, "transcript": transcript, "readback": rb,
                                              "beneficiary_id": (match or {}).get("id")})
    return {**_out(s, [rb, t("confirm", s["lang"])], "both"), "fields": fields, "risk": risk["level"]}
