"""Tests for Boliye edits on the Speak screen: proposals write nothing, saves go through the store's rules,
a removed visit is hidden (not erased), only a supervisor can restore it, and the Ask screen cannot write.
Run with: python -m pytest tests/test_register_edits.py -q
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "edits.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import live, main, seed, store  # noqa: E402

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


def person(worker_id: str, name: str) -> dict:
    return store.find_beneficiary(worker_id, name, name)


def test_ask_screen_declares_no_write_tools():
    ask = {d["name"] for d in live.declarations("ask")}
    record = {d["name"] for d in live.declarations("record")}
    assert "list_pregnant_women" in ask
    assert not ask & {"propose_visit", "propose_new_person", "propose_change", "propose_removal"}
    assert {"propose_visit", "propose_new_person", "propose_change", "propose_removal"} <= record
    res, ok, _ = live.run_tool("propose_change", {"name": "Sunita Devi", "field": "address", "value": "X"}, "w_asha", mode="ask")
    assert not ok and "not available" in res["error"]


def test_propose_new_person_writes_nothing_and_lists_similar_names():
    fresh_demo()
    before = len(store.list_beneficiaries("w_asha"))
    res, ok, _ = live.run_tool("propose_new_person",
                               {"name": "Sunita Kumar", "kind": "pregnant", "pregnancy_months": 5}, "w_asha")
    assert ok
    assert len(store.list_beneficiaries("w_asha")) == before
    assert res["draft"]["kind"] == "new_person"
    assert "Sunita Devi" in {s["name"] for s in res["draft"]["similar"]}


def test_propose_new_person_rejects_bad_months():
    res, ok, _ = live.run_tool("propose_new_person",
                               {"name": "Radha", "kind": "pregnant", "pregnancy_months": 12}, "w_asha")
    assert not ok and "outside" in res["error"]


def test_add_person_refuses_a_similar_name_until_the_worker_says_it_is_new():
    fresh_demo()
    with pytest.raises(store.Duplicate):
        store.add_beneficiary("w_asha", {"name": "Sunita Kumar", "kind": "pregnant"}, by="w_asha")
    b = store.add_beneficiary("w_asha", {"name": "Sunita Kumar", "kind": "pregnant", "pregnancy_months": 5,
                                         "address": "House 2, Rampur"}, by="w_asha", force=True)
    assert b["name"] == "Sunita Kumar" and b["address"] == "House 2, Rampur"
    assert b["pregnancy_months"] == 5
    kinds = [r["kind"] for r in store.db().execute("SELECT kind FROM changes WHERE target=?", (b["id"],)).fetchall()]
    assert kinds == ["add_person"]


def test_add_person_endpoint_returns_409_with_the_similar_names():
    fresh_demo()
    h = login("w_asha", "1111")
    r = client.post("/api/beneficiaries", headers=h, json={"name": "Sunita Kumar", "kind": "pregnant"})
    assert r.status_code == 409
    assert "Sunita Devi" in {s["name"] for s in r.json()["detail"]["similar"]}
    r = client.post("/api/beneficiaries", headers=h,
                    json={"name": "Sunita Kumar", "kind": "pregnant", "force": True})
    assert r.status_code == 201


def test_propose_change_shows_old_and_new_and_writes_nothing():
    fresh_demo()
    res, ok, _ = live.run_tool("propose_change",
                               {"name": "Sunita Devi", "field": "address", "value": "Ward 3, Rampur"}, "w_asha")
    assert ok
    change = res["draft"]["changes"]["address"]
    assert change["new"] == "Ward 3, Rampur" and change["old"]
    assert person("w_asha", "Sunita Devi")["address"] != "Ward 3, Rampur"


def test_edit_address_is_logged_with_old_and_new_values():
    fresh_demo()
    bid = person("w_asha", "Sunita Devi")["id"]
    out = store.update_beneficiary("w_asha", bid, {"address": "Ward 3, Rampur"}, by="w_asha")
    assert out["address"] == "Ward 3, Rampur"
    row = store.db().execute("SELECT detail FROM changes WHERE target=? AND kind='edit_person'", (bid,)).fetchone()
    assert json.loads(row["detail"])["address"]["new"] == "Ward 3, Rampur"


def test_another_worker_cannot_edit_this_record():
    fresh_demo()
    bid = person("w_asha", "Sunita Devi")["id"]
    assert store.update_beneficiary("w_kavita", bid, {"address": "Nowhere"}, by="w_kavita") is None


def test_propose_removal_finds_the_latest_visit_and_writes_nothing():
    fresh_demo()
    meena = person("w_asha", "Meena Bai")
    visits_before = len(store.list_visits("w_asha"))
    res, ok, _ = live.run_tool("propose_removal", {"name": "Meena Bai"}, "w_asha")
    assert ok
    assert res["draft"]["kind"] == "removal" and res["draft"]["beneficiary_id"] == meena["id"]
    assert len(store.list_visits("w_asha")) == visits_before


def test_removed_visit_is_hidden_and_a_supervisor_can_restore_it():
    fresh_demo()
    meena = person("w_asha", "Meena Bai")
    vid = store.get_beneficiary(meena["id"])["visits"][0]["id"]
    assert vid in {v["id"] for v in store.list_visits("w_asha")}

    out = store.remove_visit("w_asha", vid, "mistake", by="w_asha")
    assert out["removed_reason"] == "mistake"
    assert vid not in {v["id"] for v in store.list_visits("w_asha")}
    assert vid not in {r["visit_id"] for r in store.list_register("high_risk", "w_asha")}
    assert vid in {v["id"] for v in store.list_removed("w_asha")}
    # The row is kept: the supervisor sees the removal and its reason.
    assert store.get_visit(vid)["removed_by"] == "w_asha"

    store.restore_visit(vid, by="s_meera")
    assert vid in {v["id"] for v in store.list_visits("w_asha")}


def test_remove_rejects_an_unknown_reason():
    fresh_demo()
    vid = store.get_beneficiary(person("w_asha", "Meena Bai")["id"])["visits"][0]["id"]
    with pytest.raises(ValueError):
        store.remove_visit("w_asha", vid, "because", by="w_asha")


def test_worker_cannot_restore_and_cannot_remove_another_workers_visit():
    fresh_demo()
    h_asha, h_kavita = login("w_asha", "1111"), login("w_kavita", "2222")
    vid = store.get_beneficiary(person("w_asha", "Meena Bai")["id"])["visits"][0]["id"]
    assert client.post(f"/api/visits/{vid}/remove", headers=h_kavita, json={"reason": "mistake"}).status_code == 404
    assert client.post(f"/api/visits/{vid}/remove", headers=h_asha, json={"reason": "mistake"}).status_code == 200
    assert client.post(f"/api/visits/{vid}/restore", headers=h_asha).status_code == 403
    sup = login("s_meera", "9999")
    assert client.post(f"/api/visits/{vid}/restore", headers=sup).status_code == 200
    assert client.get("/api/removals", headers=sup).status_code == 200
