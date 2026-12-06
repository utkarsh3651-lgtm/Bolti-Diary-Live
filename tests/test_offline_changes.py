"""Changes made on a phone that was offline: a retried change is applied once, an edit made on top of a stale
value is refused with the current value (nothing written), and a retried removal is harmless.
Run with: python -m pytest tests/test_offline_changes.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "offline.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main, seed, store  # noqa: E402

seed.seed()
client = TestClient(main.app)


def fresh_demo() -> None:
    secret = store.meta("secret")
    seed.seed(force=True)
    if secret:
        store.set_meta("secret", secret)


def login(uid: str, pin: str) -> dict:
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def first_person(worker_id: str) -> dict:
    return store.list_beneficiaries(worker_id)[0]


def test_retried_edit_with_the_same_client_id_is_applied_once():
    fresh_demo()
    h = login("w_asha", "1111")
    b = first_person("w_asha")
    old = b.get("address")
    body = {"address": "Ward 7, Rampur", "base": {"address": old}, "client_id": "edit-once-1"}
    r1 = client.patch(f"/api/beneficiaries/{b['id']}", headers=h, json=body)
    assert r1.status_code == 200, r1.text
    v1 = r1.json()["version"]
    r2 = client.patch(f"/api/beneficiaries/{b['id']}", headers=h, json=body)  # the phone retries after a dropped reply
    assert r2.status_code == 200, r2.text
    assert r2.json()["version"] == v1
    conn = store.db()
    n = conn.execute("SELECT COUNT(*) AS n FROM changes WHERE client_id=?", ("edit-once-1",)).fetchone()["n"]
    assert n == 1


def test_stale_edit_is_refused_with_the_current_value_and_nothing_is_written():
    fresh_demo()
    h = login("w_asha", "1111")
    b = first_person("w_asha")
    original = b.get("address")
    # Another phone changes the address first.
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h, json={"address": "Ward 8, Rampur"})
    assert r.status_code == 200
    # This phone edited the old address while offline and sends its change on top of that old value.
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h,
                     json={"address": "Ward 9, Rampur", "base": {"address": original}, "client_id": "stale-1"})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["conflicts"][0]["field"] == "address"
    assert detail["conflicts"][0]["current"] == "Ward 8, Rampur"
    assert store.get_beneficiary(b["id"])["address"] == "Ward 8, Rampur"


def test_edit_on_the_value_the_phone_saw_applies_and_same_value_is_not_a_conflict():
    fresh_demo()
    h = login("w_asha", "1111")
    b = first_person("w_asha")
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h,
                     json={"address": "Ward 3", "base": {"address": b.get("address")}})
    assert r.status_code == 200, r.text
    # Another phone already made this same change, so a stale base for the same value is not a conflict.
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h,
                     json={"address": "Ward 3", "base": {"address": "Old address from before"}})
    assert r.status_code == 200, r.text


def test_retried_add_person_creates_one_person():
    fresh_demo()
    h = login("w_asha", "1111")
    body = {"name": "Radha Rani Offline", "kind": "pregnant", "pregnancy_months": 4, "client_id": "add-once-1"}
    r1 = client.post("/api/beneficiaries", headers=h, json=body)
    r2 = client.post("/api/beneficiaries", headers=h, json=body)
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    assert r1.json()["id"] == r2.json()["id"]
    names = [b["name"] for b in store.list_beneficiaries("w_asha") if b["name"] == "Radha Rani Offline"]
    assert len(names) == 1


def test_retried_removal_is_harmless_and_a_second_removal_says_it_is_gone():
    fresh_demo()
    h = login("w_asha", "1111")
    vid = store.db().execute("SELECT id FROM visits WHERE worker_id='w_asha' AND removed_at IS NULL LIMIT 1").fetchone()["id"]
    r1 = client.post(f"/api/visits/{vid}/remove", headers=h, json={"reason": "mistake", "client_id": "rm-once-1"})
    r2 = client.post(f"/api/visits/{vid}/remove", headers=h, json={"reason": "mistake", "client_id": "rm-once-1"})
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    # A different phone removing the same visit later gets a clear 404, which the app treats as already done.
    r3 = client.post(f"/api/visits/{vid}/remove", headers=h, json={"reason": "mistake", "client_id": "rm-other"})
    assert r3.status_code == 404
