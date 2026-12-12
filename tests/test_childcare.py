"""Child immunization, growth checks, postnatal visits and delivery recording."""
import os, sys, tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import childcare, rules, store  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()
TODAY = date.today()


def login(uid, pin):
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def by_code(card):
    return {r["code"]: r["status"] for r in card}


# ---------------------------------------------------------------- pure functions

def test_vaccine_card_statuses_by_age():
    card = by_code(childcare.vaccine_card(TODAY - timedelta(days=50), {}))
    assert card["bcg"] == "due"            # given any time in the first year
    assert card["opv0"] == "overdue"       # birth dose, late after 15 days
    assert card["opv1"] == "due" and card["penta1"] == "due"
    assert card["opv2"] == "upcoming" and card["mr1"] == "upcoming"
    given = {"opv1": "2026-01-01"}
    assert by_code(childcare.vaccine_card(TODAY - timedelta(days=50), given))["opv1"] == "given"
    assert all(r["status"] != "overdue" for r in childcare.vaccine_card(None, {}))  # no date of birth: nothing can be late


def test_next_vaccine_visit_prefers_overdue():
    card = childcare.vaccine_card(TODAY - timedelta(days=50), {})
    nxt = childcare.next_vaccine_visit(card)
    assert nxt["status"] == "overdue" and {d["code"] for d in nxt["doses"]} == {"opv0", "hepb0"}
    done = {d["code"]: "x" for d in childcare.DOSES if d["due_days"] <= 42}
    assert childcare.next_vaccine_visit(childcare.vaccine_card(TODAY - timedelta(days=50), done)) is None


def test_every_scheduled_code_has_three_language_names():
    for d in childcare.DOSES:
        assert {"en", "hi", "mr"} <= set(d["name"]), d["code"]
    assert len(childcare.CODES) == len(childcare.DOSES)


def test_growth_flags():
    d = lambda n: (TODAY - timedelta(days=n)).isoformat()
    drop = childcare.growth_flags([{"weight_kg": 5.6, "at": d(30)}], {"weight_kg": 5.2, "at": d(0)}, 4)
    assert [r["code"] for r in drop] == ["weight_loss"] and drop[0]["level"] == "watch"
    flat = childcare.growth_flags([{"weight_kg": 5.6, "at": d(30)}], {"weight_kg": 5.7, "at": d(0)}, 4)
    assert [r["code"] for r in flat] == ["growth_faltering"]
    assert childcare.growth_flags([{"weight_kg": 5.6, "at": d(7)}], {"weight_kg": 5.7, "at": d(0)}, 4) == []   # too soon to judge
    assert childcare.growth_flags([{"weight_kg": 11.0, "at": d(30)}], {"weight_kg": 11.1, "at": d(0)}, 30) == []  # older child
    assert childcare.growth_flags([], {"weight_kg": 5.2, "at": d(0)}, 4) == []  # one weighing


def test_postnatal_schedule():
    delivered = TODAY - timedelta(days=10)
    due = childcare.postnatal_due(delivered, [])
    assert due["day"] == 3 and due["days_overdue"] == 7 and due["of"] == 6
    visits = [delivered + timedelta(days=3), delivered + timedelta(days=7)]
    assert childcare.postnatal_due(delivered, visits) is None  # day 14 has not arrived
    assert childcare.postnatal_due(delivered, [delivered + timedelta(days=2)])["day"] == 7  # early day-3 visit counts
    assert childcare.postnatal_due(TODAY - timedelta(days=2), [], home_birth=True)["day"] == 1
    assert childcare.postnatal_due(TODAY - timedelta(days=2), []) is None  # institutional birth: first visit is day 3


def test_new_rules():
    assert rules.evaluate({"birth_weight_kg": 1.5})["level"] == "refer"
    assert rules.evaluate({"birth_weight_kg": 2.2})["level"] == "watch"
    assert rules.evaluate({"birth_weight_kg": 3.0})["level"] == "none"
    for code in ("jaundice", "hypothermia", "umbilical_infection", "chest_indrawing", "foul_discharge"):
        assert rules.evaluate({"symptoms": [code]})["level"] == "refer", code
        assert {"en", "hi", "mr"} <= set(rules.RULES["symptom_codes"][code])
    r = rules.evaluate_with_history({"weight_kg": 5.2, "at": TODAY.isoformat()}, [{"weight_kg": 5.6, "at": (TODAY - timedelta(days=30)).isoformat()}],
                                    kind="child", age_months=4)
    assert r["level"] == "watch" and r["reasons"][0]["code"] == "weight_loss"
    adult = rules.evaluate_with_history({"weight_kg": 50, "at": TODAY.isoformat()}, [{"weight_kg": 60, "at": (TODAY - timedelta(days=30)).isoformat()}],
                                        kind="pregnant")
    assert adult["level"] == "none"  # weight checks are for children only


# ---------------------------------------------------------------- API and demo data

def test_demo_children_vaccines_and_due_list():
    h = login("w_asha", "1111")
    diya = client.get("/api/beneficiaries/b_diya", headers=h).json()
    s = diya["vaccines"]["summary"]
    assert s["given"] == 11 and s["due"] >= 5 and s["overdue"] == 0
    assert diya["age_months"] and 3 < diya["age_months"] < 5
    due = {d["beneficiary"]["id"]: d for d in client.get("/api/home", headers=h).json()["due"]}
    assert due["b_diya"]["reason"] == "vaccine_due"
    assert due["b_kiran"]["reason"] == "postnatal_due" and due["b_baby_kiran"]["reason"] == "postnatal_due"
    ravi = client.get("/api/beneficiaries/b_ravi", headers=h).json()
    assert by_code(ravi["vaccines"]["card"])["mr1"] == "due" and by_code(ravi["vaccines"]["card"])["opv1"] == "given"
    # Diya's weight fell between two weighings; the visit carries the growth reason
    visits = [v for v in diya["visits"] if v["fields"].get("weight_kg") == 5.2]
    assert any(r["code"] == "weight_loss" for r in visits[0]["risk"]["reasons"])


def test_give_and_undo_a_vaccine():
    h = login("w_asha", "1111")
    out = client.post("/api/beneficiaries/b_diya/vaccinations", headers=h, json={"code": "opv3"})
    assert out.status_code == 200 and by_code(out.json()["vaccines"]["card"])["opv3"] == "given"
    assert client.post("/api/beneficiaries/b_diya/vaccinations", headers=h, json={"code": "opv3"}).status_code == 200  # repeat is harmless
    assert client.post("/api/beneficiaries/b_diya/vaccinations", headers=h, json={"code": "nope"}).status_code == 400
    future = (TODAY + timedelta(days=2)).isoformat()
    assert client.post("/api/beneficiaries/b_diya/vaccinations", headers=h, json={"code": "penta3", "given_on": future}).status_code == 400
    assert client.post("/api/beneficiaries/b_sunita/vaccinations", headers=h, json={"code": "bcg"}).status_code == 400  # a pregnant woman
    assert client.post("/api/beneficiaries/b_shobha/vaccinations", headers=h, json={"code": "bcg"}).status_code == 404  # another worker's
    undone = client.delete("/api/beneficiaries/b_diya/vaccinations/opv3", headers=h).json()
    assert by_code(undone["vaccines"]["card"])["opv3"] == "due"


def test_visit_with_vaccines_given_records_them_and_the_register():
    h = login("w_asha", "1111")
    body = {"client_id": "vx-visit-1", "transcript": "Ravi got measles rubella and vitamin A", "beneficiary_id": "b_ravi",
            "fields": {"patient_name": "Ravi", "beneficiary_type": "child", "weight_kg": 8.4, "vaccines_given": ["mr1", "vita1", "bogus"]}}
    v = client.post("/api/visits", headers=h, json=body).json()
    assert "child_growth" in v["registers"]
    card = by_code(client.get("/api/beneficiaries/b_ravi", headers=h).json()["vaccines"]["card"])
    assert card["mr1"] == "given" and card["vita1"] == "given" and card["pcvb"] == "due"
    entry = [r for r in client.get("/api/registers/child_growth", headers=h).json() if r["visit_id"] == v["id"]][0]
    assert entry["data"]["vaccines"] == ["mr1", "vita1"]


def test_delivery_creates_a_newborn_and_flags_danger_signs():
    h = login("w_asha", "1111")
    mother = client.post("/api/beneficiaries", headers=h, json={"name": "Parveen Delivery Test", "address": "Test lane", "kind": "pregnant", "pregnancy_months": 9}).json()
    bid = mother["id"]
    assert client.post(f"/api/beneficiaries/{bid}/delivery", headers=h, json={"outcome": "other"}).status_code == 400
    future = (TODAY + timedelta(days=1)).isoformat()
    assert client.post(f"/api/beneficiaries/{bid}/delivery", headers=h, json={"outcome": "live_birth", "delivered_on": future}).status_code == 400
    assert client.post(f"/api/beneficiaries/{bid}/delivery", headers=h, json={"outcome": "live_birth", "birth_weight_kg": 9}).status_code == 400
    assert client.post(f"/api/beneficiaries/{bid}/delivery", headers=login("w_kavita", "2222"), json={"outcome": "live_birth"}).status_code == 404
    r = client.post(f"/api/beneficiaries/{bid}/delivery", headers=h, json={
        "outcome": "live_birth", "delivered_on": (TODAY - timedelta(days=1)).isoformat(), "place": "home", "baby_sex": "girl",
        "birth_weight_kg": 1.6, "baby_symptoms": ["jaundice", "made_up"], "mother_symptoms": ["bleeding"], "birth_doses_given": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mother"]["kind"] == "postnatal" and out["mother"]["delivered_on"] == (TODAY - timedelta(days=1)).isoformat()
    baby = out["baby"]
    assert baby["kind"] == "newborn" and baby["mother_id"] == bid and baby["name"] == "Baby of Parveen Delivery Test"
    assert baby["delivery"]["birth_weight_kg"] == 1.6 and baby["delivery"]["sex"] == "girl"
    assert by_code(baby["vaccines"]["card"])["bcg"] == "given"
    alerts = {a["beneficiary_id"]: a for a in client.get("/api/alerts?status=active", headers=h).json()}
    assert baby["id"] in alerts and bid in alerts  # very low birth weight + jaundice; mother bleeding
    codes = {x["code"] for x in alerts[baby["id"]]["reasons"]}
    assert {"very_low_birth_weight", "jaundice"} <= codes
    assert client.post(f"/api/beneficiaries/{bid}/delivery", headers=h, json={"outcome": "live_birth"}).status_code == 400  # already delivered
    # a home birth is due a visit the day after, and the newborn appears on the due list
    due = {d["beneficiary"]["id"]: d["reason"] for d in client.get("/api/home", headers=h).json()["due"]}
    assert due.get(baby["id"]) in ("postnatal_due", "referral_followup")


def test_stillbirth_moves_mother_to_postnatal_without_a_baby():
    h = login("w_asha", "1111")
    m = client.post("/api/beneficiaries", headers=h, json={"name": "Nasreen Stillbirth Test", "address": "Test lane", "kind": "pregnant", "pregnancy_months": 8}).json()
    r = client.post(f"/api/beneficiaries/{m['id']}/delivery", headers=h, json={"outcome": "stillbirth"}).json()
    assert r["baby"] is None and r["mother"]["kind"] == "postnatal"


def test_new_vaccine_and_delivery_actions_are_audited_without_names():
    sup = login("s_meera", "9999")
    trail = str(client.get("/api/audit", headers=sup).json())
    assert "vaccine_given" in trail and "delivery_recorded" in trail
    assert "Parveen" not in trail and "Nasreen" not in trail


def test_extraction_schema_accepts_new_fields():
    from app import agent
    f = agent.VisitFields(vaccines_given=["bcg"], birth_weight_kg=2.9, symptoms=["jaundice"])
    assert f.vaccines_given == ["bcg"] and f.symptoms == ["jaundice"]
