"""Sign-in security, audit trail, consent, export and erasure."""
import os, sys, tempfile
from pathlib import Path

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import security, seed, store  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()


def login(uid, pin):
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_pins_are_stored_hashed_and_old_plain_pins_still_work():
    raw = store.db().execute("SELECT pin FROM users WHERE id='w_asha'").fetchone()["pin"]
    assert raw.startswith("pbkdf2$") and "1111" not in raw
    assert security.verify_pin("1111", "1111") and not security.verify_pin("1111", "1112")  # legacy plain value
    login("w_asha", "1111")


def test_lockout_after_repeated_wrong_pins_then_clears():
    security.reset_all()
    for _ in range(security.MAX_FAILS):
        assert client.post("/api/login", json={"user_id": "w_kavita", "pin": "0000"}).status_code == 401
    r = client.post("/api/login", json={"user_id": "w_kavita", "pin": "2222"})
    assert r.status_code == 429 and "Retry-After" in r.headers  # even the right PIN waits
    assert client.post("/api/login", json={"user_id": "w_asha", "pin": "1111"}).status_code == 200  # others unaffected
    security.reset_all()
    assert client.post("/api/login", json={"user_id": "w_kavita", "pin": "2222"}).status_code == 200


def test_tokens_expire_and_cannot_be_forged():
    tok = security.sign_token("secret", "w_asha", now=1_000_000)
    assert security.read_token("secret", tok, now=1_000_100) == "w_asha"
    assert security.read_token("secret", tok, now=1_000_000 + security.TOKEN_TTL_SECONDS + 5) is None
    assert security.read_token("other-secret", tok, now=1_000_100) is None
    assert client.get("/api/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_new_pin_rules():
    assert security.valid_new_pin("4827") and security.valid_new_pin("482715")
    for bad in ("1111", "1234", "4321", "12", "abcd", "1234567"):
        assert not security.valid_new_pin(bad), bad


def test_change_pin_then_demo_hint_disappears():
    h = login("w_kavita", "2222")
    assert client.post("/api/me/pin", headers=h, json={"old_pin": "9999", "new_pin": "4827"}).status_code == 401
    assert client.post("/api/me/pin", headers=h, json={"old_pin": "2222", "new_pin": "1234"}).status_code == 400
    try:
        assert client.post("/api/me/pin", headers=h, json={"old_pin": "2222", "new_pin": "4827"}).status_code == 200
        assert client.post("/api/login", json={"user_id": "w_kavita", "pin": "2222"}).status_code == 401
        login("w_kavita", "4827")
        opts = {o["id"]: o for o in client.get("/api/login-options").json()}
        assert opts["w_kavita"]["demo_pin"] is None and opts["w_asha"]["demo_pin"] == "1111"
    finally:
        store.set_pin("w_kavita", "2222")
        security.reset_all()


def test_audit_trail_is_supervisor_only_and_holds_no_names():
    worker, sup = login("w_asha", "1111"), login("s_meera", "9999")
    assert client.get("/api/audit", headers=worker).status_code == 403
    body = {"client_id": "audit-1", "transcript": "x", "fields": {"patient_name": "Sunita", "pregnancy_months": 7, "systolic": 118, "diastolic": 76}}
    assert client.post("/api/visits", headers=worker, json=body).status_code == 200
    rows = client.get("/api/audit", headers=sup).json()
    actions = {r["action"] for r in rows}
    assert {"login", "visit_saved"} <= actions
    # "118" as a number, not inside a random id or timestamp (a bare substring check failed about one run in ten)
    import re
    assert "Sunita" not in str(rows) and not re.search(r"(?<![\w.])118(?![\w.])", str(rows))
    assert client.get("/api/audit?action=visit_saved", headers=sup).json()[0]["actor"] == "w_asha"
    # a supervisor reading a woman's record leaves a trace
    client.get("/api/beneficiaries/b_sunita", headers=sup)
    assert any(r["action"] == "view_person" and r["target"] == "b_sunita" for r in client.get("/api/audit", headers=sup).json())


def test_failed_logins_are_audited():
    security.reset_all()
    client.post("/api/login", json={"user_id": "w_asha", "pin": "0000"})
    sup = login("s_meera", "9999")
    assert any(r["action"] == "login_failed" for r in client.get("/api/audit", headers=sup).json())
    security.reset_all()


def test_consent_export_and_erase():
    h, sup = login("w_asha", "1111"), login("s_meera", "9999")
    p = client.post("/api/beneficiaries", headers=h, json={"name": "Zeenat Test Bano", "address": "Test lane", "kind": "pregnant", "pregnancy_months": 3}).json()
    bid = p["id"]
    assert p.get("consent_at") is None  # new people start without family-contact consent
    assert client.post(f"/api/beneficiaries/{bid}/consent", headers=h, json={"given": True}).json()["consent_at"]
    assert client.post(f"/api/beneficiaries/{bid}/consent", headers=h, json={"given": False}).json()["consent_at"] is None
    client.post("/api/visits", headers=h, json={"client_id": "erase-1", "beneficiary_id": bid, "transcript": "t",
                                              "fields": {"patient_name": "Zeenat", "systolic": 150, "diastolic": 100, "symptoms": ["severe_headache"]}})
    exp = client.get(f"/api/beneficiaries/{bid}/export", headers=h)
    assert exp.status_code == 200 and exp.json()["person"]["name"] == "Zeenat Test Bano" and len(exp.json()["visits"]) == 1
    assert client.get(f"/api/beneficiaries/{bid}/export", headers=login("w_kavita", "2222")).status_code == 404  # not her worker
    assert client.delete(f"/api/beneficiaries/{bid}", headers=h).status_code == 400  # needs ?confirm=erase
    assert client.delete(f"/api/beneficiaries/{bid}?confirm=erase", headers=login("w_kavita", "2222")).status_code == 404
    r = client.delete(f"/api/beneficiaries/{bid}?confirm=erase", headers=h)
    assert r.status_code == 200 and r.json()["erased"] == {"visits": 1, "alerts": 1}
    assert client.get(f"/api/beneficiaries/{bid}", headers=h).status_code == 404
    assert not store.db().execute("SELECT 1 FROM register_entries WHERE beneficiary_id=?", (bid,)).fetchone()
    trail = str(client.get("/api/audit", headers=sup).json())
    assert "person_erased" in trail and "Zeenat" not in trail
    assert "Zeenat" not in str([dict(r) for r in store.db().execute("SELECT detail FROM changes")])  # change log scrubbed too


def test_demo_people_have_consent():
    assert store.get_beneficiary("b_sunita")["consent_at"]
