"""Supervisor overview: where cases are piling up by village, and a weekly digest to send on.

Pure reads over the store. Every number comes from records; the digest text is written from templates, not by a model,
so it never states something the records do not show.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import store

STALE_HOURS = 48


def _hours_since(ts: str) -> float:
    return (store.now() - datetime.fromisoformat(ts)).total_seconds() / 3600


def villages() -> list[dict]:
    """One row per village, ordered by how much needs attention first."""
    week = store.iso(store.now() - timedelta(days=7))
    rows: dict[str, dict] = {}
    for w in store.list_users("worker"):
        v = rows.setdefault(w["village"] or "—", {
            "village": w["village"] or "—", "workers": [], "pregnant": 0, "children": 0, "postnatal": 0,
            "open_referrals": 0, "stale_referrals": 0, "overdue_visits": 0, "vaccines_overdue": 0,
            "care_gaps": 0, "visits_7d": 0})
        bens = store.list_beneficiaries(w["id"])
        v["workers"].append(w["name"])
        v["pregnant"] += sum(b["kind"] == "pregnant" for b in bens)
        v["children"] += sum(b["kind"] in ("child", "newborn") for b in bens)
        v["postnatal"] += sum(b["kind"] == "postnatal" for b in bens)
        for a in store.list_alerts(w["id"], "active"):
            v["open_referrals"] += 1
            v["stale_referrals"] += _hours_since(a["created_at"]) > STALE_HOURS
        for d in store.due_today(w["id"]):
            if d["reason"] != "referral_followup" and (d["reason"] in ("overdue", "vaccine_overdue") or d["days_overdue"] > 3):
                v["overdue_visits"] += 1
        for b in bens:
            if b["kind"] in ("child", "newborn"):
                v["vaccines_overdue"] += store.childcare.vaccine_summary(store.vaccine_card(b))["overdue"]
        v["care_gaps"] += len(store.care_gaps(w["id"]))
        v["visits_7d"] += len(store.list_visits(w["id"], since=week))
    for v in rows.values():
        v["attention"] = v["open_referrals"] * 3 + v["stale_referrals"] * 3 + v["overdue_visits"] + v["care_gaps"] + v["vaccines_overdue"]
    return sorted(rows.values(), key=lambda r: -r["attention"])


def weekly_facts(days: int = 7) -> dict:
    end = store.now()
    start = end - timedelta(days=days)
    s_iso = store.iso(start)
    workers = store.list_users("worker")
    visits = [x for w in workers for x in store.list_visits(w["id"], since=s_iso)]
    alerts = store.list_alerts()
    new = [a for a in alerts if a["created_at"] >= s_iso]
    closed = [a for a in alerts if a["status"] == "resolved" and a["updated_at"] >= s_iso]
    active = [a for a in alerts if a["status"] != "resolved"]
    stale = [a for a in active if _hours_since(a["created_at"]) > STALE_HOURS]
    vill = villages()
    return {
        "from": start.date().isoformat(), "to": end.date().isoformat(), "days": days,
        "workers": len(workers), "visits": len(visits),
        "new_referrals": len(new), "closed_referrals": len(closed), "open_referrals": len(active), "stale_referrals": len(stale),
        "stale_names": [a["beneficiary_name"] for a in stale][:5],
        "care_gaps": sum(v["care_gaps"] for v in vill), "vaccines_overdue": sum(v["vaccines_overdue"] for v in vill),
        "overdue_visits": sum(v["overdue_visits"] for v in vill),
        "top_villages": [{"village": v["village"], "open": v["open_referrals"], "overdue": v["overdue_visits"]}
                         for v in vill if v["attention"]][:3],
        "quiet_workers": [w["name"] for w in workers if not any(x["worker_id"] == w["id"] for x in visits)],
    }


T = {
    "en": {
        "head": "Weekly summary, {from} to {to}: {visits} visits by {workers} workers.",
        "ref": "{new_referrals} new referrals, {closed_referrals} closed, {open_referrals} still open.",
        "stale": "{stale_referrals} open for more than 48 hours: {stale_names}.",
        "villages": "Most attention needed: {villages}.",
        "village_item": "{village} ({open} open referrals, {overdue} overdue visits)",
        "gaps": "{care_gaps} women with care gaps and {vaccines_overdue} overdue vaccine doses.",
        "quiet": "No visits recorded this week by: {quiet_workers}.",
        "calm": "No open referrals.",
    },
    "hi": {
        "head": "साप्ताहिक सारांश, {from} से {to}: {workers} कार्यकर्ताओं की {visits} भेंट।",
        "ref": "{new_referrals} नए रेफरल, {closed_referrals} बंद, {open_referrals} अभी खुले।",
        "stale": "{stale_referrals} रेफरल 48 घंटे से ज़्यादा से खुले हैं: {stale_names}।",
        "villages": "सबसे ज़्यादा ध्यान चाहिए: {villages}।",
        "village_item": "{village} ({open} खुले रेफरल, {overdue} छूटी भेंट)",
        "gaps": "{care_gaps} महिलाओं की देखभाल में कमी और {vaccines_overdue} टीके की खुराक बाकी।",
        "quiet": "इस हफ़्ते इनकी कोई भेंट दर्ज नहीं: {quiet_workers}।",
        "calm": "कोई रेफरल खुला नहीं है।",
    },
    "mr": {
        "head": "साप्ताहिक सारांश, {from} ते {to}: {workers} कार्यकर्त्यांच्या {visits} भेटी.",
        "ref": "{new_referrals} नवीन रेफरल, {closed_referrals} बंद, {open_referrals} अजून उघडे.",
        "stale": "{stale_referrals} रेफरल 48 तासांपेक्षा जास्त उघडे आहेत: {stale_names}.",
        "villages": "सर्वात जास्त लक्ष हवे: {villages}.",
        "village_item": "{village} ({open} उघडे रेफरल, {overdue} चुकलेल्या भेटी)",
        "gaps": "{care_gaps} महिलांच्या काळजीत कमतरता आणि {vaccines_overdue} लसीच्या मात्रा बाकी.",
        "quiet": "या आठवड्यात यांची कोणतीही भेट नोंदलेली नाही: {quiet_workers}.",
        "calm": "कोणतेही रेफरल उघडे नाही.",
    },
}


def digest(lang: str = "en", days: int = 7) -> dict:
    lang = lang if lang in T else "en"
    f, t = weekly_facts(days), T[lang]
    sep = ", "
    lines = [t["head"].format(**{"from": f["from"], "to": f["to"], "visits": f["visits"], "workers": f["workers"]}),
             t["ref"].format(**f)]
    if not f["open_referrals"]:
        lines = [lines[0], t["calm"]]
    if f["stale_referrals"]:
        lines.append(t["stale"].format(stale_referrals=f["stale_referrals"], stale_names=sep.join(f["stale_names"])))
    if f["top_villages"]:
        items = sep.join(t["village_item"].format(**v) for v in f["top_villages"])
        lines.append(t["villages"].format(villages=items))
    if f["care_gaps"] or f["vaccines_overdue"]:
        lines.append(t["gaps"].format(**f))
    if f["quiet_workers"]:
        lines.append(t["quiet"].format(quiet_workers=sep.join(f["quiet_workers"])))
    return {"text": " ".join(lines), "facts": f, "lang": lang, "source": "records"}
