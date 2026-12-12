"""Alert delivery, photo import, supervisor overview and digest, snapshot backup, visit date checks."""
import asyncio, os, sqlite3, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import agent, notify, overview, snapshot, store  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()


def login(uid, pin):
    r = client.post("/api/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def visit(h, cid, name, fields, bid=None, **extra):
    body = {"client_id": cid, "transcript": "t", "fields": {"patient_name": name, **fields}, **extra}
    if bid:
        body["beneficiary_id"] = bid
    r = client.post("/api/visits", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- alert delivery

class Sent(list):
    def __call__(self, channel, to, text):
        self.append((channel, to, text))


def test_referral_notifies_family_and_supervisor_and_records_attempts():
    sent = Sent()
    notify.configure(provider="fake", sender=sent, channels=["whatsapp"])
    try:
        h = login("w_asha", "1111")
        v = visit(h, "notify-1", "Anita", {"systolic": 150, "diastolic": 100, "symptoms": ["severe_headache"]}, bid="b_anita")
        assert v["alert_id"]
        assert len(sent) == 2 and all(s[0] == "whatsapp" for s in sent)
        texts = " ".join(s[2] for s in sent)
        assert "Anita Kushwaha" in texts and "108" in texts
        family = next(s[2] for s in sent if "108" in s[2])
        assert "पीएचसी" in family  # the family message is in the worker's language (Hindi for Asha)
        assert "Weight" not in texts and "Hb" not in texts  # the danger reasons only
        log = client.get(f"/api/alerts/{v['alert_id']}/notifications", headers=h).json()
        assert {(r["recipient"], r["status"]) for r in log} == {("family", "sent"), ("supervisor", "sent")}
        assert all("•" in (r["to_number"] or "") for r in log)  # numbers are masked in the log
        assert client.get(f"/api/alerts/{v['alert_id']}/notifications", headers=login("w_kavita", "2222")).status_code == 404
    finally:
        notify.configure(provider="off", sender=None, channels=["whatsapp"])


def test_family_is_not_messaged_without_consent():
    sent = Sent()
    notify.configure(provider="fake", sender=sent, channels=["whatsapp"])
    try:
        h = login("w_asha", "1111")
        p = client.post("/api/beneficiaries", headers=h, json={"name": "Noor No Consent", "kind": "pregnant", "pregnancy_months": 6, "address": "Test lane"}).json()
        v = visit(h, "notify-2", "Noor", {"systolic": 160, "diastolic": 110, "symptoms": ["convulsions"]}, bid=p["id"])
        log = client.get(f"/api/alerts/{v['alert_id']}/notifications", headers=h).json()
        by = {r["recipient"]: r for r in log}
        assert by["family"]["status"] == "skipped" and "consent" in by["family"]["error"]
        assert by["supervisor"]["status"] == "sent" and len(sent) == 1
        client.post(f"/api/beneficiaries/{p['id']}/consent", headers=h, json={"given": True})
        assert client.post(f"/api/alerts/{v['alert_id']}/notify", headers=h).json()["queued"]
        assert len(sent) == 3  # supervisor again, plus the family now that she agreed
    finally:
        notify.configure(provider="off", sender=None, channels=["whatsapp"])


def test_a_failing_provider_never_breaks_saving_and_is_recorded():
    def boom(channel, to, text):
        raise RuntimeError("network down")
    notify.configure(provider="fake", sender=boom, channels=["whatsapp"])
    try:
        h = login("w_asha", "1111")
        v = visit(h, "notify-3", "Gita", {"systolic": 145, "diastolic": 95, "symptoms": ["swelling_face_hands"]}, bid="b_gita")
        assert v["alert_id"]
        log = client.get(f"/api/alerts/{v['alert_id']}/notifications", headers=h).json()
        assert {r["status"] for r in log} == {"failed"} and "network down" in log[0]["error"]
    finally:
        notify.configure(provider="off", sender=None, channels=["whatsapp"])


def test_provider_off_records_skipped():
    h = login("w_asha", "1111")
    v = visit(h, "notify-4", "Rekha", {"systolic": 142, "diastolic": 92, "symptoms": ["blurred_vision"]}, bid="b_rekha")
    log = client.get(f"/api/alerts/{v['alert_id']}/notifications", headers=h).json()
    assert log and {r["status"] for r in log} == {"skipped"}
    assert client.get("/api/health").json()["alert_delivery"] == "off"


def test_sms_channel_uses_the_sms_sender():
    sent = Sent()
    notify.configure(provider="fake", sender=sent, channels=["sms", "whatsapp"])
    try:
        h = login("w_asha", "1111")
        visit(h, "notify-5", "Seema", {"systolic": 150, "diastolic": 96, "symptoms": ["blurred_vision"]}, bid="b_seema")
        assert {s[0] for s in sent} == {"sms", "whatsapp"} and len(sent) == 4
    finally:
        notify.configure(provider="off", sender=None, channels=["whatsapp"])


# ---------------------------------------------------------------- photo import

def test_photo_import_returns_drafts_and_saves_nothing(monkeypatch):
    h = login("w_asha", "1111")
    before = len(store.list_visits("w_asha"))

    async def fake(image, mime, lang):
        assert image == b"JPEGDATA" and mime == "image/jpeg"
        return {"page_note": None, "rows": [
            {"row_text": "Sunita 7m BP 150/98 headache", "date": "2026-12-01", "patient_name": "Sunita", "patient_name_latin": None,
             "beneficiary_type": "pregnant", "pregnancy_months": 7, "systolic": 150, "diastolic": 98, "weight_kg": None, "hemoglobin": None,
             "muac_cm": None, "child_age_months": None, "symptoms": ["severe_headache"], "medicines": [], "notes": None, "confidence": "high"},
            {"row_text": "smudged", "date": None, "patient_name": "Unknown Person", "patient_name_latin": None, "beneficiary_type": None,
             "pregnancy_months": None, "systolic": None, "diastolic": None, "weight_kg": None, "hemoglobin": None, "muac_cm": None,
             "child_age_months": None, "symptoms": [], "medicines": [], "notes": None, "confidence": "low"}]}
    monkeypatch.setattr(agent, "ENABLED", True)
    monkeypatch.setattr(agent, "read_register_photo", fake)
    r = client.post("/api/import/photo", headers=h, files={"image": ("p.jpg", b"JPEGDATA", "image/jpeg")})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert rows[0]["match"]["id"] == "b_sunita" and rows[0]["risk"]["level"] == "refer" and rows[0]["confidence"] == "high"
    assert rows[1]["match"] is None and rows[1]["confidence"] == "low" and rows[1]["fields"] == {"patient_name": "Unknown Person"}
    assert len(store.list_visits("w_asha")) == before  # drafts only
    assert client.post("/api/import/photo", headers=h, files={"image": ("p.txt", b"x", "text/plain")}).status_code == 415
    assert client.post("/api/import/photo", headers=h, files={"image": ("p.jpg", b"x" * 8_000_001, "image/jpeg")}).status_code == 413
    assert client.post("/api/import/photo", headers=login("s_meera", "9999"), files={"image": ("p.jpg", b"x", "image/jpeg")}).status_code == 403


def test_photo_import_needs_gemini():
    h = login("w_asha", "1111")
    assert client.post("/api/import/photo", headers=h, files={"image": ("p.jpg", b"x", "image/jpeg")}).status_code == 503


def test_imported_row_saves_on_its_own_date_and_old_or_future_dates_are_refused():
    h = login("w_asha", "1111")
    day = (datetime.now(timezone.utc) - timedelta(days=12)).date().isoformat()
    v = visit(h, "import-1", "Anita", {"pregnancy_months": 3, "systolic": 112, "diastolic": 72}, bid="b_anita", recorded_at=day, source="import")
    assert v["created_at"].startswith(day)
    body = {"client_id": "import-2", "fields": {"patient_name": "Anita"}, "beneficiary_id": "b_anita"}
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    assert client.post("/api/visits", headers=h, json={**body, "recorded_at": future}).status_code == 422
    assert client.post("/api/visits", headers=h, json={**body, "recorded_at": "2020-01-01"}).status_code == 422
    assert client.post("/api/visits", headers=h, json={**body, "recorded_at": "not a date"}).status_code == 422
    z = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert client.post("/api/visits", headers=h, json={**body, "client_id": "import-3", "recorded_at": z}).status_code == 200


# ---------------------------------------------------------------- supervisor overview and digest

def test_village_overview_and_digest():
    sup = login("s_meera", "9999")
    rows = client.get("/api/supervisor/villages", headers=sup).json()
    by = {r["village"]: r for r in rows}
    assert {"Rampur", "Shirur"} <= set(by)
    assert by["Rampur"]["open_referrals"] >= 1 and by["Rampur"]["children"] >= 3 and by["Rampur"]["postnatal"] >= 1
    assert rows == sorted(rows, key=lambda r: -r["attention"])
    assert client.get("/api/supervisor/villages", headers=login("w_asha", "1111")).status_code == 403
    for lang in ("en", "hi", "mr"):
        d = client.get(f"/api/supervisor/digest?lang={lang}", headers=sup).json()
        assert d["lang"] == lang and str(d["facts"]["visits"]) in d["text"] and d["source"] == "records"
    en = client.get("/api/supervisor/digest", headers=sup).json()
    assert "Weekly summary" in en["text"] and en["facts"]["workers"] == 2
    assert client.get("/api/supervisor/digest?days=0", headers=sup).json()["facts"]["days"] == 1  # clamped


def test_digest_only_states_what_the_records_show():
    f = overview.weekly_facts(7)
    assert f["open_referrals"] == len([a for a in store.list_alerts() if a["status"] != "resolved"])
    text = overview.digest("en", 7)["text"]
    assert ("still open" in text) or ("No open referrals" in text)


# ---------------------------------------------------------------- snapshot backup and restore

class FakeBlob:
    def __init__(self, store_, name):
        self.s, self.name = store_, name

    def exists(self):
        return self.name in self.s

    def download_to_filename(self, path):
        Path(path).write_bytes(self.s[self.name])

    def upload_from_filename(self, path):
        self.s[self.name] = Path(path).read_bytes()


class FakeBucket:
    def __init__(self):
        self.s = {}

    def blob(self, name):
        return FakeBlob(self.s, name)


def test_snapshot_uploads_when_changed_and_restores_when_missing(tmp_path):
    bucket = FakeBucket()
    snapshot.configure(lambda: bucket)
    try:
        assert snapshot.snapshot_now(store.db(), store._lock) is True
        assert snapshot.snapshot_now(store.db(), store._lock) is False  # nothing changed
        store.set_meta("snap_test", "x")
        assert snapshot.snapshot_now(store.db(), store._lock) is True
        uploaded = tmp_path / "check.db"
        uploaded.write_bytes(bucket.s[snapshot.OBJECT])
        assert sqlite3.connect(uploaded).execute("SELECT value FROM meta WHERE key='snap_test'").fetchone()[0] == "x"
        target = tmp_path / "fresh" / "bolti.db"
        assert snapshot.restore_if_missing(target) is True and target.exists()
        assert sqlite3.connect(target).execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3
        assert snapshot.restore_if_missing(target) is False  # a local database is never overwritten
        bucket.s[snapshot.OBJECT] = b"not a database"
        assert snapshot.restore_if_missing(tmp_path / "other" / "bolti.db") is False  # damaged snapshot refused
        assert not (tmp_path / "other" / "bolti.db").exists()
    finally:
        snapshot.configure(None)


def test_snapshot_is_off_without_a_bucket():
    assert snapshot.enabled() is False and snapshot.snapshot_now(store.db(), store._lock) is False


def test_backup_download_is_supervisor_only_and_audited():
    assert client.get("/api/admin/backup", headers=login("w_asha", "1111")).status_code == 403
    sup = login("s_meera", "9999")
    r = client.get("/api/admin/backup", headers=sup)
    assert r.status_code == 200 and r.content[:15] == b"SQLite format 3"
    assert any(a["action"] == "backup_downloaded" for a in client.get("/api/audit", headers=sup).json())
