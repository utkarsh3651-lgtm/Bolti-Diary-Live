"""Official-format exports built from the same visit records.

HMIS: a month's counts for the ANC, child-nutrition and referral items a Sub-Centre reports in the
national Health Management Information System. Item wording follows HMIS; the exact item numbers vary by
state format version, so the mapping should be confirmed with the district HMIS officer before use.
The MCP card (Mother and Child Protection Card) copy is rendered on the phone from /api/beneficiaries/{id}.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone

from . import store

IFA = ("iron", "ifa")


def _month_bounds(month: str | None) -> tuple[str, str, str]:
    today = date.today()
    try:
        y, m = (int(x) for x in (month or "").split("-"))
        date(y, m, 1)
    except Exception:
        y, m = today.year, today.month
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    last = calendar.monthrange(y, m)[1]
    end = datetime(y, m, last, 23, 59, 59, tzinfo=timezone.utc)
    return f"{y:04d}-{m:02d}", store.iso(start), store.iso(end)


def _qty(fields: dict, words: tuple[str, ...]) -> int:
    return sum(int(md.get("quantity") or 0) for md in fields.get("medicines") or []
               if any(w in (md.get("name") or "").lower() for w in words))


ITEMS = [
    # code, section, English, Hindi, Marathi
    ("anc_registered", "anc", "Pregnant women registered for ANC (first visit this month)", "ANC के लिए पंजीकृत गर्भवती महिलाएँ (इस महीने पहली भेंट)", "ANC साठी नोंदणी झालेल्या गर्भवती (या महिन्यात पहिली भेट)"),
    ("anc_first_trimester", "anc", "  of which registered within the first trimester (up to 3 months)", "  इनमें पहली तिमाही (3 महीने तक) में पंजीकृत", "  त्यापैकी पहिल्या तिमाहीत (3 महिन्यांपर्यंत) नोंदणी"),
    ("anc_checkups", "anc", "ANC check-ups done (visits with BP recorded)", "ANC जाँच हुईं (BP दर्ज वाली भेंट)", "ANC तपासण्या (BP नोंदलेल्या भेटी)"),
    ("anc_4plus", "anc", "Pregnant women who have received 4 or more ANC check-ups", "4 या अधिक ANC जाँच वाली गर्भवती महिलाएँ", "4 किंवा अधिक ANC तपासण्या झालेल्या गर्भवती"),
    ("htn_new", "anc", "New cases of pregnant women with hypertension detected (BP ≥ 140/90)", "उच्च रक्तचाप के नए मामले (BP ≥ 140/90)", "उच्च रक्तदाबाच्या नव्या केसेस (BP ≥ 140/90)"),
    ("hb_tested", "anc", "Pregnant women tested for haemoglobin", "हीमोग्लोबिन जाँच वाली गर्भवती महिलाएँ", "हिमोग्लोबिन तपासलेल्या गर्भवती"),
    ("hb_below_11", "anc", "  of which Hb below 11 g/dL (anaemic)", "  इनमें Hb 11 से कम (एनीमिया)", "  त्यापैकी Hb 11 पेक्षा कमी (रक्तक्षय)"),
    ("hb_below_7", "anc", "  of which Hb below 7 g/dL (severe anaemia)", "  इनमें Hb 7 से कम (गंभीर एनीमिया)", "  त्यापैकी Hb 7 पेक्षा कमी (तीव्र रक्तक्षय)"),
    ("ifa_women", "anc", "Pregnant women given IFA tablets", "IFA गोली पाने वाली गर्भवती महिलाएँ", "IFA गोळ्या दिलेल्या गर्भवती"),
    ("ifa_tablets", "anc", "IFA tablets distributed", "बाँटी गई IFA गोलियाँ", "वाटलेल्या IFA गोळ्या"),
    ("calcium_tablets", "anc", "Calcium tablets distributed", "बाँटी गई कैल्शियम गोलियाँ", "वाटलेल्या कॅल्शियम गोळ्या"),
    ("high_risk_referred", "referral", "High-risk cases referred to PHC (danger signs)", "PHC रेफर किए गए हाई-रिस्क केस", "PHC ला पाठवलेल्या हाय-रिस्क केसेस"),
    ("children_muac", "child", "Children measured for MUAC", "MUAC मापे गए बच्चे", "MUAC मोजलेली मुले"),
    ("children_sam", "child", "  of which MUAC below 11.5 cm (severe acute malnutrition)", "  इनमें MUAC 11.5 से कम (गंभीर कुपोषण)", "  त्यापैकी MUAC 11.5 पेक्षा कमी (तीव्र कुपोषण)"),
    ("children_mam", "child", "  of which MUAC 11.5–12.5 cm (moderate acute malnutrition)", "  इनमें MUAC 11.5–12.5 (मध्यम कुपोषण)", "  त्यापैकी MUAC 11.5–12.5 (मध्यम कुपोषण)"),
    ("home_visits", "activity", "Home visits recorded", "दर्ज घर-भेंट", "नोंदलेल्या गृहभेटी"),
]
SECTIONS = {"anc": "Ante-natal care", "referral": "Referral", "child": "Child health & nutrition", "activity": "Worker activity"}
SECTIONS_I18N = {
    "anc": {"en": "Ante-natal care", "hi": "प्रसव-पूर्व देखभाल", "mr": "प्रसूतीपूर्व काळजी"},
    "referral": {"en": "Referral", "hi": "रेफरल", "mr": "रेफरल"},
    "child": {"en": "Child health & nutrition", "hi": "बच्चों का स्वास्थ्य और पोषण", "mr": "बालआरोग्य व पोषण"},
    "activity": {"en": "Worker activity", "hi": "कार्यकर्ता की गतिविधि", "mr": "कार्यकर्ता उपक्रम"},
}


def hmis_month(worker_id: str | None, month: str | None = None) -> dict:
    month, start, end = _month_bounds(month)
    q = "SELECT v.*, b.kind AS b_kind FROM visits v JOIN beneficiaries b ON b.id=v.beneficiary_id WHERE 1=1"
    args: list = []
    if worker_id:
        q += " AND v.worker_id=?"; args.append(worker_id)
    all_visits = [store._row(r) for r in store.db().execute(q + " ORDER BY v.created_at", args).fetchall()]
    upto = [v for v in all_visits if v["created_at"] <= end]
    inm = [v for v in upto if v["created_at"] >= start]
    preg = lambda v: v["b_kind"] == "pregnant" or v["fields"].get("pregnancy_months")  # noqa: E731

    first: dict[str, dict] = {}
    for v in upto:
        if preg(v):
            first.setdefault(v["beneficiary_id"], v)
    registered = [v for v in first.values() if v["created_at"] >= start]
    bp_count: dict[str, int] = {}
    htn_new, htn_seen = set(), set()
    for v in upto:
        f = v["fields"]
        if preg(v) and f.get("systolic"):
            bp_count[v["beneficiary_id"]] = bp_count.get(v["beneficiary_id"], 0) + 1
            high = (f.get("systolic") or 0) >= 140 or (f.get("diastolic") or 0) >= 90
            if high and v["beneficiary_id"] not in htn_seen and v["created_at"] >= start:
                htn_new.add(v["beneficiary_id"])
            if high:
                htn_seen.add(v["beneficiary_id"])
    hb = {v["beneficiary_id"]: v["fields"]["hemoglobin"] for v in inm if preg(v) and v["fields"].get("hemoglobin")}
    muac = {v["beneficiary_id"]: v["fields"]["muac_cm"] for v in inm if v["fields"].get("muac_cm")}
    aq = "SELECT COUNT(*) FROM alerts WHERE level='refer' AND created_at BETWEEN ? AND ?" + (" AND worker_id=?" if worker_id else "")
    referred = store.db().execute(aq, (start, end, worker_id) if worker_id else (start, end)).fetchone()[0]

    values = {
        "anc_registered": len(registered),
        "anc_first_trimester": sum(1 for v in registered if (v["fields"].get("pregnancy_months") or 99) <= 3),
        "anc_checkups": sum(1 for v in inm if preg(v) and v["fields"].get("systolic")),
        "anc_4plus": sum(1 for n in bp_count.values() if n >= 4),
        "htn_new": len(htn_new),
        "hb_tested": len(hb),
        "hb_below_11": sum(1 for x in hb.values() if x < 11),
        "hb_below_7": sum(1 for x in hb.values() if x < 7),
        "ifa_women": len({v["beneficiary_id"] for v in inm if _qty(v["fields"], IFA)}),
        "ifa_tablets": sum(_qty(v["fields"], IFA) for v in inm),
        "calcium_tablets": sum(_qty(v["fields"], ("calcium",)) for v in inm),
        "high_risk_referred": referred,
        "children_muac": len(muac),
        "children_sam": sum(1 for x in muac.values() if x < 11.5),
        "children_mam": sum(1 for x in muac.values() if 11.5 <= x < 12.5),
        "home_visits": len(inm),
    }
    items = [{"code": c, "section": sec, "section_label": SECTIONS[sec], "section_label_i18n": SECTIONS_I18N[sec], "label": {"en": en, "hi": hi, "mr": mr}, "value": values[c]}
             for c, sec, en, hi, mr in ITEMS]
    return {"month": month, "from": start[:10], "to": end[:10], "items": items,
            "note": "HMIS-style monthly summary generated from voice-recorded visits. Item numbering differs by state "
                    "format version; confirm the mapping with the district HMIS officer before submission."}
