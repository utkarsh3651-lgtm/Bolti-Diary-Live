"""Voice edits beyond name and address: months of pregnancy, vaccines, and archiving a person.
Proposals write nothing; saves go through the store's rules; archived people leave every list and come back on restore.
Run with: python -m pytest tests/test_crud_voice.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "crud.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import live, main, seed, store  # noqa: E402

seed.seed()
client = TestClient(main.app)


def fresh_demo() -> None:
    secret = store.meta("secret") or "test-signing-secret"
    seed.seed(force=True)
    store.set_meta("secret", secret)


def login(uid: str, pin: str) -> dict:
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def person(worker_id: str, name: str) -> dict:
    return store.find_beneficiary(worker_id, name, name)


def pregnant(worker_id: str = "w_asha") -> dict:
    return next(b for b in store.list_beneficiaries(worker_id) if b["kind"] == "pregnant")


def test_new_tools_exist_only_on_the_speak_screen():
    ask = {d["name"] for d in live.declarations("ask")}
    record = {d["name"] for d in live.declarations("record")}
    assert not ask & {"propose_vaccine", "propose_archive"}
    assert {"propose_vaccine", "propose_archive", "propose_change"} <= record


def test_propose_months_shows_old_and_new_and_writes_nothing():
    fresh_demo()
    b = pregnant()
    before = store.get_beneficiary(b["id"])["pregnancy_months"]
    res, ok, _ = live.run_tool("propose_change", {"name": b["name"], "field": "pregnancy_months", "months": 7}, "w_asha")
    assert ok, res
    ch = res["draft"]["changes"]["pregnancy_months"]
    assert ch["new"] == 7 and ch["old"] is not None
    assert store.get_beneficiary(b["id"])["pregnancy_months"] == before


def test_months_outside_range_or_for_a_child_are_refused():
    fresh_demo()
    b = pregnant()
    res, ok, _ = live.run_tool("propose_change", {"name": b["name"], "field": "pregnancy_months", "months": 14}, "w_asha")
    assert not ok and "outside" in res["error"]
    res, ok, _ = live.run_tool("propose_change", {"name": "Ravi", "field": "pregnancy_months", "months": 5}, "w_asha")
    assert not ok and "not on the list as a pregnant" in res["error"]
    res, ok, _ = live.run_tool("propose_change", {"name": b["name"], "field": "pregnancy_months"}, "w_asha")
    assert not ok


def test_patch_updates_months_and_counts_on_from_today():
    fresh_demo()
    h = login("w_asha", "1111")
    b = pregnant()
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h,
                     json={"pregnancy_months": 6.5, "base": {"pregnancy_months": b["current_months"]}})
    assert r.status_code == 200, r.text
    assert r.json()["pregnancy_months"] == 6.5
    assert r.json()["current_months"] == 6.5  # recorded today, so no drift yet


def test_patch_months_refuses_when_the_record_moved_on():
    fresh_demo()
    h = login("w_asha", "1111")
    b = pregnant()
    r = client.patch(f"/api/beneficiaries/{b['id']}", headers=h,
                     json={"pregnancy_months": 6, "base": {"pregnancy_months": (b["current_months"] or 0) + 2}})
    assert r.status_code == 409


def test_patch_rejects_months_for_a_child():
    fresh_demo()
    h = login("w_asha", "1111")
    kid = person("w_asha", "Ravi")
    r = client.patch(f"/api/beneficiaries/{kid['id']}", headers=h, json={"pregnancy_months": 5})
    assert r.status_code == 400


def test_propose_vaccine_checks_child_and_record():
    fresh_demo()
    code = live.VACCINE_CODES[0]
    res, ok, _ = live.run_tool("propose_vaccine", {"name": "Ravi", "vaccine": code}, "w_asha")
    if ok:
        d = res["draft"]
        assert d["kind"] == "vaccine" and d["action"] == "given" and d["code"] == code
        assert code not in store.given_vaccines(d["beneficiary_id"])  # a proposal writes nothing
    else:
        assert "already recorded" in res["error"]  # the demo child may have this dose in the card
    mother = pregnant()
    res, ok, _ = live.run_tool("propose_vaccine", {"name": mother["name"], "vaccine": code}, "w_asha")
    assert not ok and "not a child" in res["error"]
    res, ok, _ = live.run_tool("propose_vaccine", {"name": "Ravi", "vaccine": "nonsense"}, "w_asha")
    assert not ok


def test_propose_vaccine_undo_needs_a_recorded_dose():
    fresh_demo()
    kid = person("w_asha", "Ravi")
    code = next(c for c in live.VACCINE_CODES if c not in store.given_vaccines(kid["id"]))
    res, ok, _ = live.run_tool("propose_vaccine", {"name": "Ravi", "vaccine": code, "action": "undo"}, "w_asha")
    assert not ok and "not recorded" in res["error"]
    store.record_vaccination("w_asha", kid["id"], code, None, by="w_asha")
    res, ok, _ = live.run_tool("propose_vaccine", {"name": "Ravi", "vaccine": code, "action": "undo"}, "w_asha")
    assert ok and res["draft"]["action"] == "undo"


def test_propose_archive_reports_what_it_hides_and_changes_nothing():
    fresh_demo()
    b = pregnant()
    res, ok, _ = live.run_tool("propose_archive", {"name": b["name"]}, "w_asha")
    assert ok, res
    d = res["draft"]
    assert d["kind"] == "archive" and d["beneficiary_id"] == b["id"] and "visits" in d and "open_alerts" in d
    assert person("w_asha", b["name"]) is not None
    res, ok, _ = live.run_tool("propose_archive", {"name": "Nobody Here"}, "w_asha")
    assert not ok


def test_archived_person_leaves_every_list_and_comes_back_on_restore():
    fresh_demo()
    h = login("w_asha", "1111")
    b = pregnant()
    r = client.post(f"/api/beneficiaries/{b['id']}/archive", headers=h, json={"client_id": "c-arch-1"})
    assert r.status_code == 200, r.text
    assert b["id"] not in [x["id"] for x in store.list_beneficiaries("w_asha")]
    assert b["id"] not in [x["id"] for x in client.get("/api/beneficiaries", headers=h).json()]
    assert store.find_beneficiary("w_asha", b["name"], b["name"]) is None
    # nothing was deleted
    assert store.get_beneficiary(b["id"])["visits"] is not None
    # the same request sent twice (a retry from the offline queue) does no harm
    assert client.post(f"/api/beneficiaries/{b['id']}/archive", headers=h, json={"client_id": "c-arch-1"}).status_code == 200
    r = client.post(f"/api/beneficiaries/{b['id']}/restore", headers=h)
    assert r.status_code == 200
    assert b["id"] in [x["id"] for x in store.list_beneficiaries("w_asha")]


def test_another_worker_cannot_archive_or_restore():
    fresh_demo()
    h = login("w_kavita", "2222")
    b = pregnant("w_asha")
    assert client.post(f"/api/beneficiaries/{b['id']}/archive", headers=h, json={}).status_code == 404
    assert client.post(f"/api/beneficiaries/{b['id']}/restore", headers=h).status_code == 404


def test_archive_and_restore_are_audited_without_names():
    fresh_demo()
    h = login("w_asha", "1111")
    b = pregnant()
    client.post(f"/api/beneficiaries/{b['id']}/archive", headers=h, json={})
    client.post(f"/api/beneficiaries/{b['id']}/restore", headers=h)
    rows = store.list_audit(50, None, None)
    actions = [r["action"] for r in rows]
    assert "person_archived" in actions and "person_restored" in actions
    assert b["name"] not in str([r for r in rows if r["action"] in ("person_archived", "person_restored")])
