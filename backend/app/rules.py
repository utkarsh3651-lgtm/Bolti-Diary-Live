"""Fixed danger-sign rules. Deterministic on purpose: the agent never decides who is at risk.

The same JSON file is evaluated by web/js/rules.js on the phone, so a worker sees the
same alert offline that the server raises when the visit syncs.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).resolve().parents[2] / "shared" / "danger_rules.json"
RULES: dict[str, Any] = json.loads(RULES_PATH.read_text(encoding="utf-8"))
T = RULES["thresholds"]
LANGS = ("en", "hi", "mr")

BP_TEXT = {
    "en": "Blood pressure {s}/{d}",
    "hi": "बीपी {s}/{d}",
    "mr": "रक्तदाब {s}/{d}",
}
BP_CRIT = {"en": " (very high)", "hi": " (बहुत ज़्यादा)", "mr": " (खूप जास्त)"}
HB_TEXT = {"en": "Haemoglobin {v} g/dL", "hi": "हीमोग्लोबिन {v}", "mr": "हिमोग्लोबिन {v}"}
MUAC_TEXT = {"en": "MUAC {v} cm", "hi": "MUAC {v} सेमी", "mr": "MUAC {v} सेमी"}


def _num(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def _label(code: str) -> dict[str, str]:
    return RULES["symptom_codes"].get(code, RULES["symptom_codes"]["other"])


def evaluate(fields: dict[str, Any]) -> dict[str, Any]:
    """Return {"level": "refer"|"watch"|"none", "reasons": [{code, level, text:{en,hi,mr}}]}."""
    reasons: list[dict[str, Any]] = []
    symptoms = [s for s in fields.get("symptoms") or [] if s not in set(fields.get("denied_symptoms") or [])]

    s, d = _num(fields.get("systolic")), _num(fields.get("diastolic"))
    bp_high = False
    if s or d:
        if (s and s >= T["bp_refer_systolic"]) or (d and d >= T["bp_refer_diastolic"]):
            bp_high = True
            critical = (s and s >= T["bp_critical_systolic"]) or (d and d >= T["bp_critical_diastolic"])
            text = {
                lang: BP_TEXT[lang].format(s=int(s or 0), d=int(d or 0)) + (BP_CRIT[lang] if critical else "")
                for lang in LANGS
            }
            reasons.append({"code": "high_bp", "level": "refer", "text": text})

    hb = _num(fields.get("hemoglobin"))
    if hb is not None and hb > 0:
        if hb < T["hb_refer_below"]:
            reasons.append({"code": "severe_anaemia", "level": "refer", "text": {l: HB_TEXT[l].format(v=hb) for l in LANGS}})
        elif hb < T["hb_watch_below"]:
            reasons.append({"code": "anaemia", "level": "watch", "text": {l: HB_TEXT[l].format(v=hb) for l in LANGS}})

    muac = _num(fields.get("muac_cm"))
    if muac is not None and muac > 0:
        if muac < T["muac_refer_below_cm"]:
            reasons.append({"code": "sam", "level": "refer", "text": {l: MUAC_TEXT[l].format(v=muac) for l in LANGS}})
        elif muac < T["muac_watch_below_cm"]:
            reasons.append({"code": "mam", "level": "watch", "text": {l: MUAC_TEXT[l].format(v=muac) for l in LANGS}})

    for code in symptoms:
        if code in RULES["refer_today_symptoms"]:
            reasons.append({"code": code, "level": "refer", "text": _label(code)})
    for combo in RULES["combinations"]:
        if bp_high and any(c in symptoms for c in combo["when_bp_high_and_any"]):
            reasons.append({"code": combo["id"], "level": "refer", "text": combo["label"]})
    for code in symptoms:
        if code in RULES["watch_symptoms"] and not any(r["code"] == code for r in reasons):
            if not (bp_high and code in ("swelling_feet", "headache")):
                reasons.append({"code": code, "level": "watch", "text": _label(code)})

    level = "refer" if any(r["level"] == "refer" for r in reasons) else "watch" if reasons else "none"
    return {"level": level, "reasons": reasons}


TREND_TEXT = {
    "en": "BP rising at {n} visits in a row: {seq}",
    "hi": "बीपी लगातार {n} भेंट से बढ़ रहा है: {seq}",
    "mr": "बीपी सलग {n} भेटींपासून वाढत आहे: {seq}",
}


def bp_trend(history: list[dict], fields: dict | None = None) -> dict | None:
    """Rising systolic BP across the last 3 readings (oldest first). Catches what a single visit can't show."""
    readings = [(int(h["systolic"]), int(h.get("diastolic") or 0)) for h in history if h.get("systolic")]
    if fields and fields.get("systolic"):
        readings.append((int(fields["systolic"]), int(fields.get("diastolic") or 0)))
    last = readings[-3:]
    if len(last) < 3:
        return None
    sys_ = [r[0] for r in last]
    if not (sys_[0] < sys_[1] < sys_[2]) or sys_[2] - sys_[0] < 10 or sys_[2] < 120:
        return None
    seq = " → ".join(f"{a}/{b}" if b else str(a) for a, b in last)
    return {"code": "bp_rising", "level": "watch", "text": {l: TREND_TEXT[l].format(n=3, seq=seq) for l in LANGS}}


def evaluate_with_history(fields: dict, history: list[dict]) -> dict:
    risk = evaluate(fields)
    trend = bp_trend(history, fields)
    if trend:
        risk["reasons"].append(trend)
        if risk["level"] == "none":
            risk["level"] = "watch"
    return risk
