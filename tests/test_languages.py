"""Bengali and Telugu support: every label and template exists, and the API accepts the new language codes."""
import os, re, sys, tempfile
from pathlib import Path

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import childcare, notify, rules  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()
ALL = ("en", "hi", "mr", "bn", "te")


def login(uid, pin):
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_every_symptom_and_combination_label_exists_in_all_languages():
    for code, labels in rules.RULES["symptom_codes"].items():
        assert set(ALL) <= set(labels), (code, set(ALL) - set(labels))
        assert all(labels[l].strip() for l in ALL)
    for combo in rules.RULES["combinations"]:
        assert set(ALL) <= set(combo["label"])


def test_rule_texts_cover_every_language_and_keep_the_numbers():
    risk = rules.evaluate({"systolic": 165, "diastolic": 112, "hemoglobin": 6.5, "muac_cm": 11, "birth_weight_kg": 1.5})
    assert risk["level"] == "refer"
    for r in risk["reasons"]:
        assert set(ALL) <= set(r["text"]), r["code"]
    by = {r["code"]: r["text"] for r in risk["reasons"]}
    for lang in ALL:
        assert "165/112" in by["high_bp"][lang] and "6.5" in by["severe_anaemia"][lang] and "11" in by["sam"][lang]
        assert "1.5" in by["very_low_birth_weight"][lang]


def test_trend_and_growth_texts_cover_every_language():
    hist = [{"systolic": 118, "diastolic": 76}, {"systolic": 126, "diastolic": 80}]
    trend = rules.evaluate_with_history({"systolic": 134, "diastolic": 86}, hist)["reasons"][0]
    assert set(ALL) <= set(trend["text"]) and all("134/86" in trend["text"][l] for l in ALL)
    g = childcare.growth_flags([{"weight_kg": 5.6, "at": "2026-11-01"}], {"weight_kg": 5.2, "at": "2026-12-01"}, 4)[0]
    assert set(ALL) <= set(g["text"]) and all("5.2" in g["text"][l] for l in ALL)


def test_notification_templates_have_the_same_placeholders_in_every_language():
    for table in (notify.FAMILY, notify.SUPERVISOR):
        assert set(ALL) <= set(table)
        holders = {l: set(re.findall(r"\{(\w+)\}", table[l])) for l in ALL}
        assert len({frozenset(h) for h in holders.values()}) == 1, holders
    assert "108" in notify.FAMILY["bn"] and "108" in notify.FAMILY["te"]  # the ambulance number survives translation


def test_api_accepts_bengali_and_telugu():
    h = login("w_asha", "1111")
    for lang in ("bn", "te"):
        b = client.get(f"/api/briefing?lang={lang}", headers=h)
        assert b.status_code == 200 and b.json()["text"]  # built-in text is English where there is no translation
        a = client.post("/api/ask", headers=h, json={"question": "who is due today", "lang": lang})
        assert a.status_code == 200 and a.json()["answer"]
        assert client.get(f"/api/reports/hmis?format=csv&lang={lang}", headers=h).status_code == 200
    assert client.get("/api/briefing?lang=xx", headers=h).status_code == 200  # unknown codes fall back to English


def test_extraction_prompt_names_the_new_languages():
    from app import agent
    assert "Bengali" in agent.LANG_NAMES["bn"] and "Telugu" in agent.LANG_NAMES["te"]
