"""Deterministic briefing and question answering, used when Gemini is not configured or unreachable."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import store


def _join(names: list[str], lang: str) -> str:
    if len(names) <= 1:
        return "".join(names)
    word = {"en": " and ", "hi": " और ", "mr": " आणि "}[lang]
    return ", ".join(names[:-1]) + word + names[-1]


def briefing_facts(worker: dict) -> dict:
    due = store.due_today(worker["id"])
    alerts = store.list_alerts(worker["id"], "active")
    y0 = datetime.combine(date.today() - timedelta(days=1), datetime.min.time()).astimezone()
    t0 = datetime.combine(date.today(), datetime.min.time()).astimezone()
    yesterday = [v for v in store.list_visits(worker["id"], since=y0.isoformat()) if v["created_at"] < t0.isoformat()]
    return {
        "worker_first_name": worker["name"].split()[0],
        "part_of_day": "morning" if datetime.now().hour < 12 else "afternoon" if datetime.now().hour < 17 else "evening",
        "date": date.today().isoformat(),
        "urgent_referrals": [{"name": a["beneficiary_name"], "status": a["status"],
                              "reasons": [r["text"]["en"] for r in a["reasons"]]} for a in alerts],
        "visits_due_today": [{"name": d["beneficiary"]["name"], "reason": d["reason"],
                              "days_overdue": d["days_overdue"]} for d in due if d["reason"] != "referral_followup"],
        "visits_saved_yesterday": len(yesterday),
        "care_gaps": [{"name": g["beneficiary"]["name"], "gaps": [
            {"bp_rising": "BP rising over 3 visits", "anc": f"{x.get('have')} of {x.get('need')} ANC check-ups",
             "ifa": f"{x.get('have')} of {x.get('need')} iron tablets", "bp_missing": "BP not taken last visit"}[x["code"]]
            for x in g["gaps"]]} for g in store.care_gaps(worker["id"])[:4]],
    }


def briefing_text(facts: dict, lang: str) -> str:
    name = facts["worker_first_name"]
    pod = facts.get("part_of_day", "morning")
    urgent = [u["name"] for u in facts["urgent_referrals"]]
    due = [d["name"] for d in facts["visits_due_today"]]
    if lang == "hi":
        s = [f"{ {'morning': 'सुप्रभात', 'afternoon': 'नमस्ते', 'evening': 'शुभ संध्या'}[pod] } {name} जी।"]
        if urgent:
            s.append(f"सबसे ज़रूरी: {_join(urgent, lang)} को आज PHC पहुँचाना है, खतरे के लक्षण दर्ज हैं।")
        s.append(f"आज {len(due)} घर-भेंट बाकी हैं: {_join(due, lang)}।" if due else "आज कोई घर-भेंट बाकी नहीं है।")
        if facts.get("care_gaps"):
            s.append(f"{_join([g['name'] for g in facts['care_gaps'][:3]], lang)} की देखभाल में कुछ कमी है, ऐप में देखें।")
        s.append("आपका दिन शुभ हो।")
    elif lang == "mr":
        s = [f"{ {'morning': 'सुप्रभात', 'afternoon': 'नमस्कार', 'evening': 'शुभ संध्याकाळ'}[pod] } {name} ताई."]
        if urgent:
            s.append(f"सर्वात तातडीचे: {_join(urgent, lang)} यांना आज PHC ला पोहोचवायचे आहे, धोक्याची लक्षणे नोंदली आहेत.")
        s.append(f"आज {len(due)} गृहभेटी बाकी आहेत: {_join(due, lang)}." if due else "आज कोणतीही गृहभेट बाकी नाही.")
        if facts.get("care_gaps"):
            s.append(f"{_join([g['name'] for g in facts['care_gaps'][:3]], lang)} यांच्या काळजीत काही उणीवा आहेत, ॲपमध्ये पहा.")
        s.append("तुमचा दिवस चांगला जावो.")
    else:
        s = [f"Good {pod}, {name}."]
        if urgent:
            s.append(f"Most urgent: {_join(urgent, 'en')} {'needs' if len(urgent) == 1 else 'need'} to reach the PHC today because danger signs were recorded.")
        s.append(f"You have {len(due)} home {'visit' if len(due) == 1 else 'visits'} due today: {_join(due, 'en')}." if due else "No home visits are due today.")
        if facts.get("care_gaps"):
            s.append("Care gaps: " + "; ".join(f"{g['name']}, {g['gaps'][0].lower()}" for g in facts["care_gaps"][:2]) + ".")
        s.append("Have a good day.")
    return " ".join(s)


URGENT = r"follow|urgent|danger|refer|risk|phc|ज़रूरी|जरूरी|खतर|रेफर|तातडी|धोक"
DUE = r"\bdue\b|today.*visit|visit.*today|whom.*visit|बाकी|किसके घर|कोणाच्या घरी|आज.*भेट"
NAMES_ONLY = r"only names|names only|just names|सिर्फ नाम|केवल नाम|फक्त नावे|फक्त नाव"
COUNT_TODAY = r"how many.*(today|visits)|कितने|किती"


def answer(question: str, lang: str, worker_id: str) -> str:
    q = question.lower()
    if re.search(r"iron|tablet|गोली|गोळ्या|आयरन|check.?up|जाँच|तपासण|missed|behind|कमी|उणीव", q):
        gaps = store.care_gaps(worker_id)
        if gaps:
            names = [g["beneficiary"]["name"] for g in gaps]
            return {"en": f"Care gaps: {_join(names, 'en')}. Open Home to see what each one is missing.",
                    "hi": f"देखभाल में कमी: {_join(names, 'hi')}। होम पर हर एक की कमी देखें।",
                    "mr": f"काळजीतील उणीवा: {_join(names, 'mr')}. होमवर प्रत्येकाची उणीव पहा."}[lang]
    names_only = re.search(NAMES_ONLY, q)
    for b in store.list_beneficiaries(worker_id):
        first = b["name"].split()[0].lower()
        if first in q or (b["name_latin"] and b["name_latin"].split()[0].lower() in q):
            full = store.get_beneficiary(b["id"])
            last = next((v for v in full["visits"]), None)
            if not last:
                return {"en": f"{b['name']} has no saved visits yet.", "hi": f"{b['name']} की अभी कोई भेंट दर्ज नहीं है।",
                        "mr": f"{b['name']} यांची अजून कोणतीही भेट नोंदलेली नाही."}[lang]
            f = last["fields"]
            bp = f"{f['systolic']}/{f['diastolic']}" if f.get("systolic") else None
            d = last["created_at"][:10]
            if lang == "hi":
                return f"{b['name']} की पिछली भेंट {d} को हुई" + (f", बीपी {bp} था" if bp else "") + "।"
            if lang == "mr":
                return f"{b['name']} यांची मागील भेट {d} रोजी झाली" + (f", रक्तदाब {bp} होता" if bp else "") + "."
            return f"{b['name']}'s last visit was on {d}" + (f", with blood pressure {bp}" if bp else "") + "."
    if re.search(URGENT, q):
        names = [a["beneficiary_name"] for a in store.list_alerts(worker_id, "active")]
        if names_only:
            return ", ".join(names) or {"en": "No one.", "hi": "कोई नहीं।", "mr": "कोणीही नाही."}[lang]
        if not names:
            return {"en": "No one needs a same-day referral right now.", "hi": "अभी किसी को आज रेफर करने की ज़रूरत नहीं है।",
                    "mr": "सध्या कोणालाही आज रेफर करण्याची गरज नाही."}[lang]
        return {"en": f"{_join(names, 'en')} {'needs' if len(names) == 1 else 'need'} a same-day PHC follow-up.",
                "hi": f"{_join(names, 'hi')} को आज PHC फ़ॉलो-अप चाहिए।",
                "mr": f"{_join(names, 'mr')} यांना आज PHC फॉलो-अप हवा आहे."}[lang]
    if re.search(DUE, q):
        names = [d["beneficiary"]["name"] for d in store.due_today(worker_id)]
        if names_only:
            return ", ".join(names) or "-"
        return {"en": f"{len(names)} visits are due today: {_join(names, 'en')}." if names else "No visits are due today.",
                "hi": f"आज {len(names)} भेंट बाकी हैं: {_join(names, 'hi')}।" if names else "आज कोई भेंट बाकी नहीं है।",
                "mr": f"आज {len(names)} भेटी बाकी आहेत: {_join(names, 'mr')}." if names else "आज कोणतीही भेट बाकी नाही."}[lang]
    if re.search(COUNT_TODAY, q):
        n = store.worker_stats(worker_id)["visits_today"]
        return {"en": f"You have saved {n} visits today.", "hi": f"आज आपने {n} भेंट दर्ज की हैं।",
                "mr": f"आज तुम्ही {n} भेटी नोंदवल्या आहेत."}[lang]
    return {"en": "I could not find that in your saved records. Try asking about a name, today's visits or follow-ups.",
            "hi": "यह जानकारी आपके रिकॉर्ड में नहीं मिली। किसी नाम, आज की भेंट या फ़ॉलो-अप के बारे में पूछें।",
            "mr": "ही माहिती तुमच्या नोंदींमध्ये सापडली नाही. एखादे नाव, आजच्या भेटी किंवा फॉलो-अपबद्दल विचारा."}[lang]
