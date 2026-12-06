"""Register database. One confirmed visit fans out into every register it belongs to.

SQLite keeps `docker compose up` key-free and offline-friendly. The interface is small
(save_visit / list_* / update_alert) so a Firestore implementation can replace it on Cloud Run.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import rules

DB_PATH = Path(os.environ.get("BOLTI_DB", Path(__file__).resolve().parents[1] / "data" / "bolti.db"))
_lock = threading.RLock()

# Demo contact number for WhatsApp alerts; real deployments store each family's own number.
DEMO_PHONE = "+919027332533"


def default_phone() -> str | None:
    return os.environ.get("ALERT_WHATSAPP_NUMBER") or (DEMO_PHONE if os.environ.get("BOLTI_DEMO", "true").lower() != "false" else None)


REGISTERS = ["home_visit", "anc", "medicine", "child_growth", "high_risk"]

# Time-saved estimate: each register line written by hand vs. one spoken sentence per visit.
# Assumptions (shown in the app): ~3 min per handwritten line, ~1 min to speak and confirm a visit.
MIN_PER_ENTRY = float(os.environ.get("BOLTI_MIN_PER_ENTRY", "3"))
SPOKEN_MIN_PER_VISIT = float(os.environ.get("BOLTI_SPOKEN_MIN", "1"))


def minutes_saved(entries: int, visits: int) -> int:
    return max(0, round(entries * MIN_PER_ENTRY - visits * SPOKEN_MIN_PER_VISIT))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT, role TEXT, village TEXT, pin TEXT, language TEXT, phone TEXT,
  supervisor_id TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS beneficiaries (
  id TEXT PRIMARY KEY, worker_id TEXT, name TEXT, name_latin TEXT, kind TEXT, village TEXT, phone TEXT,
  husband TEXT, pregnancy_months REAL, months_recorded_on TEXT, child_age_months REAL,
  last_visit_at TEXT, created_at TEXT, address TEXT);
CREATE TABLE IF NOT EXISTS visits (
  id TEXT PRIMARY KEY, client_id TEXT UNIQUE, worker_id TEXT, beneficiary_id TEXT, transcript TEXT,
  language TEXT, fields TEXT, risk TEXT, source TEXT, created_at TEXT, synced_at TEXT);
CREATE TABLE IF NOT EXISTS register_entries (
  id TEXT PRIMARY KEY, register TEXT, visit_id TEXT, worker_id TEXT, beneficiary_id TEXT, data TEXT,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS alerts (
  id TEXT PRIMARY KEY, visit_id TEXT, worker_id TEXT, beneficiary_id TEXT, level TEXT, reasons TEXT,
  status TEXT, history TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS changes (
  id TEXT PRIMARY KEY, worker_id TEXT, kind TEXT, target TEXT, detail TEXT, by TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS idx_visits_worker ON visits(worker_id, created_at);
CREATE INDEX IF NOT EXISTS idx_reg ON register_entries(register, worker_id, created_at);
"""


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


_db: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = _conn()
        _db.executescript(SCHEMA)
        # Databases created before addresses existed get the column added in place.
        if "address" not in {r["name"] for r in _db.execute("PRAGMA table_info(beneficiaries)")}:
            _db.execute("ALTER TABLE beneficiaries ADD COLUMN address TEXT")
            _db.commit()
        # Removed visits stay in the table, hidden from registers. Added in place for older databases.
        have = {r["name"] for r in _db.execute("PRAGMA table_info(visits)")}
        for col in ("removed_at", "removed_by", "removed_reason"):
            if col not in have:
                _db.execute(f"ALTER TABLE visits ADD COLUMN {col} TEXT")
        if "version" not in {r["name"] for r in _db.execute("PRAGMA table_info(beneficiaries)")}:
            _db.execute("ALTER TABLE beneficiaries ADD COLUMN version INTEGER DEFAULT 1")
        if "client_id" not in {r["name"] for r in _db.execute("PRAGMA table_info(changes)")}:
            _db.execute("ALTER TABLE changes ADD COLUMN client_id TEXT")
        _db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_changes_client ON changes(client_id)")
        _db.commit()
    return _db


def _row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    if r is None:
        return None
    d = dict(r)
    for k in ("fields", "risk", "data", "reasons", "history"):
        if k in d and isinstance(d[k], str):
            d[k] = json.loads(d[k])
    return d


def meta(key: str, default: str | None = None) -> str | None:
    r = db().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_meta(key: str, value: str) -> None:
    with _lock:
        db().execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))
        db().commit()


# ---------------------------------------------------------------- users

def get_user(user_id: str) -> dict | None:
    return _row(db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


def list_users(role: str | None = None) -> list[dict]:
    q = "SELECT id,name,role,village,language,phone,last_seen FROM users"
    rows = db().execute(q + (" WHERE role=?" if role else "") + " ORDER BY role DESC, name", (role,) if role else ()).fetchall()
    return [dict(r) for r in rows]


def touch_user(user_id: str) -> None:
    with _lock:
        db().execute("UPDATE users SET last_seen=? WHERE id=?", (iso(), user_id))
        db().commit()


# ---------------------------------------------------------------- beneficiaries

def _norm(name: str | None) -> str:
    return re.sub(r"[^a-zऀ-ॿ ]", "", (name or "").lower()).strip()


def current_months(b: dict) -> float | None:
    if b.get("pregnancy_months") is None or not b.get("months_recorded_on"):
        return b.get("pregnancy_months")
    days = (date.today() - date.fromisoformat(b["months_recorded_on"][:10])).days
    return round(min(10.0, b["pregnancy_months"] + days / 30.4), 1)


def list_beneficiaries(worker_id: str | None = None) -> list[dict]:
    q = "SELECT * FROM beneficiaries" + (" WHERE worker_id=?" if worker_id else "") + " ORDER BY name"
    out = []
    for r in db().execute(q, (worker_id,) if worker_id else ()).fetchall():
        b = dict(r)
        b["current_months"] = current_months(b)
        out.append(b)
    return out


def find_beneficiary(worker_id: str, name: str | None, name_latin: str | None = None) -> dict | None:
    """Match spoken names like "Sunita" or "सुनीता" to "Sunita Devi"."""
    cands = list_beneficiaries(worker_id)
    keys = {k for k in (_norm(name), _norm(name_latin)) if k}
    if not keys:
        return None
    for b in cands:  # exact full name
        if {_norm(b["name"]), _norm(b["name_latin"])} & keys:
            return b
    if any(len(k.split()) > 1 for k in keys):
        return None  # a full name that did not match exactly is a different person, not a first-name match
    firsts = {k.split()[0] for k in keys}
    hits = [b for b in cands if {(_norm(b["name"]).split() or [""])[0], (_norm(b["name_latin"]).split() or [""])[0]} & firsts]
    return hits[0] if len(hits) == 1 else None


def get_beneficiary(bid: str) -> dict | None:
    b = _row(db().execute("SELECT * FROM beneficiaries WHERE id=?", (bid,)).fetchone())
    if not b:
        return None
    b["current_months"] = current_months(b)
    b["visits"] = [_row(r) for r in db().execute(
        "SELECT * FROM visits WHERE beneficiary_id=? ORDER BY created_at DESC", (bid,)).fetchall()]
    b["alerts"] = [_row(r) for r in db().execute(
        "SELECT * FROM alerts WHERE beneficiary_id=? ORDER BY created_at DESC", (bid,)).fetchall()]
    return b


def _create_beneficiary(worker_id: str, fields: dict, when: datetime) -> dict:
    worker = get_user(worker_id) or {}
    kind = fields.get("beneficiary_type") or ("pregnant" if fields.get("pregnancy_months") else "other")
    b = {
        "id": "b_" + uuid.uuid4().hex[:10], "worker_id": worker_id,
        "name": (fields.get("patient_name") or "New beneficiary").strip(),
        "name_latin": (fields.get("patient_name_latin") or fields.get("patient_name") or "").strip(),
        "kind": kind, "village": worker.get("village"), "phone": default_phone(), "husband": None,
        "pregnancy_months": None, "months_recorded_on": None, "child_age_months": None,
        "last_visit_at": None, "created_at": iso(when), "address": (fields.get("address") or "").strip() or None,
    }
    db().execute("INSERT INTO beneficiaries (id,worker_id,name,name_latin,kind,village,phone,husband,pregnancy_months,"
                 "months_recorded_on,child_age_months,last_visit_at,created_at,address) VALUES (:id,:worker_id,:name,"
                 ":name_latin,:kind,:village,:phone,:husband,:pregnancy_months,:months_recorded_on,:child_age_months,"
                 ":last_visit_at,:created_at,:address)", b)
    return b


# ---------------------------------------------------------------- visits → registers

def _summary(fields: dict, lang: str = "en") -> str:
    parts = []
    if fields.get("pregnancy_months"):
        parts.append(f"{fields['pregnancy_months']} months pregnant")
    if fields.get("systolic") and fields.get("diastolic"):
        parts.append(f"BP {fields['systolic']}/{fields['diastolic']}")
    labels = rules.RULES["symptom_codes"]
    for code in fields.get("symptoms") or []:
        parts.append(labels.get(code, labels["other"])["en"])
    for m in fields.get("medicines") or []:
        parts.append(f"gave {m.get('name')}" + (f" ×{m['quantity']}" if m.get("quantity") else ""))
    return ", ".join(parts) or (fields.get("notes") or "Home visit")


def save_visit(worker_id: str, payload: dict, when: datetime | None = None) -> dict:
    """Write one confirmed visit to every register. Idempotent on client_id (offline retries)."""
    with _lock:
        conn = db()
        client_id = payload.get("client_id") or uuid.uuid4().hex
        existing = conn.execute("SELECT id FROM visits WHERE client_id=?", (client_id,)).fetchone()
        if existing:
            return get_visit(existing["id"]) | {"duplicate": True}

        fields = payload.get("fields") or {}
        when = when or (datetime.fromisoformat(payload["recorded_at"]) if payload.get("recorded_at") else now())
        b = None
        if payload.get("beneficiary_id"):
            b = _row(conn.execute("SELECT * FROM beneficiaries WHERE id=? AND worker_id=?",
                                  (payload["beneficiary_id"], worker_id)).fetchone())
        b = b or find_beneficiary(worker_id, fields.get("patient_name"), fields.get("patient_name_latin"))
        b = b or _create_beneficiary(worker_id, fields, when)
        # server is authoritative; never trust the client's risk. History adds the BP trend check.
        risk = rules.evaluate_with_history(fields, bp_history(b["id"], before=iso(when)))

        kind = fields.get("beneficiary_type") or b["kind"]
        if fields.get("pregnancy_months"):
            kind = "pregnant"
        updates = {"last_visit_at": iso(when), "kind": kind}
        if fields.get("pregnancy_months"):
            updates |= {"pregnancy_months": fields["pregnancy_months"], "months_recorded_on": when.date().isoformat()}
        if fields.get("child_age_months"):
            updates["child_age_months"] = fields["child_age_months"]
        conn.execute("UPDATE beneficiaries SET " + ",".join(f"{k}=?" for k in updates) + " WHERE id=?",
                     (*updates.values(), b["id"]))

        vid = "v_" + uuid.uuid4().hex[:12]
        conn.execute("INSERT INTO visits (id,client_id,worker_id,beneficiary_id,transcript,language,fields,risk,source,"
                     "created_at,synced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            vid, client_id, worker_id, b["id"], payload.get("transcript", ""), payload.get("language", "en-IN"),
            json.dumps(fields, ensure_ascii=False), json.dumps(risk, ensure_ascii=False),
            payload.get("source", "voice"), iso(when), iso()))

        def reg(register: str, data: dict) -> None:
            conn.execute("INSERT INTO register_entries VALUES (?,?,?,?,?,?,?)", (
                "r_" + uuid.uuid4().hex[:12], register, vid, worker_id, b["id"],
                json.dumps(data, ensure_ascii=False), iso(when)))

        name = b["name"]
        reg("home_visit", {"name": name, "kind": kind, "summary": _summary(fields), "risk": risk["level"],
                            "symptoms": fields.get("symptoms") or [], "systolic": fields.get("systolic"),
                            "diastolic": fields.get("diastolic"), "pregnancy_months": fields.get("pregnancy_months"),
                            "medicines": [{"name": m.get("name"), "quantity": m.get("quantity")} for m in (fields.get("medicines") or [])]})
        if kind == "pregnant" or fields.get("systolic") or fields.get("pregnancy_months"):
            reg("anc", {"name": name, "months": fields.get("pregnancy_months"),
                        "bp": f"{fields['systolic']}/{fields['diastolic']}" if fields.get("systolic") and fields.get("diastolic") else None,
                        "weight_kg": fields.get("weight_kg"), "hemoglobin": fields.get("hemoglobin"),
                        "symptoms": fields.get("symptoms") or [], "risk": risk["level"]})
        for med in fields.get("medicines") or []:
            reg("medicine", {"name": name, "medicine": med.get("name"), "quantity": med.get("quantity")})
        if kind == "child" or fields.get("muac_cm") or fields.get("child_age_months"):
            reg("child_growth", {"name": name, "age_months": fields.get("child_age_months"),
                                 "weight_kg": fields.get("weight_kg"), "muac_cm": fields.get("muac_cm"), "risk": risk["level"]})
        alert_id = None
        if risk["level"] == "refer":
            reg("high_risk", {"name": name, "reasons": [r["text"]["en"] for r in risk["reasons"] if r["level"] == "refer"],
                              "action": "Same-day PHC referral"})
            alert_id = "a_" + uuid.uuid4().hex[:10]
            conn.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?)", (
                alert_id, vid, worker_id, b["id"], "refer",
                json.dumps([r for r in risk["reasons"] if r["level"] == "refer"], ensure_ascii=False), "open",
                json.dumps([{"status": "open", "at": iso(when), "by": worker_id, "note": "Raised by danger-sign rules"}]),
                iso(when), iso(when)))
        conn.commit()
        visit = get_visit(vid)
        visit["alert_id"] = alert_id
        visit["registers"] = [r["register"] for r in conn.execute(
            "SELECT register FROM register_entries WHERE visit_id=?", (vid,)).fetchall()]
        visit["minutes_saved"] = minutes_saved(len(visit["registers"]), 1)
        return visit


def get_visit(vid: str) -> dict:
    v = _row(db().execute("SELECT v.*, b.name AS beneficiary_name, b.phone AS beneficiary_phone, b.village, b.kind "
                          "FROM visits v JOIN beneficiaries b ON b.id=v.beneficiary_id WHERE v.id=?", (vid,)).fetchone())
    return v or {}


def list_visits(worker_id: str | None = None, since: str | None = None, limit: int = 200) -> list[dict]:
    q = "SELECT v.*, b.name AS beneficiary_name FROM visits v JOIN beneficiaries b ON b.id=v.beneficiary_id WHERE v.removed_at IS NULL"
    args: list[Any] = []
    if worker_id:
        q += " AND v.worker_id=?"; args.append(worker_id)
    if since:
        q += " AND v.created_at>=?"; args.append(since)
    q += " ORDER BY v.created_at DESC LIMIT ?"; args.append(limit)
    return [_row(r) for r in db().execute(q, args).fetchall()]


def list_register(register: str, worker_id: str | None = None, limit: int = 300) -> list[dict]:
    q = ("SELECT r.*, u.name AS worker_name FROM register_entries r JOIN users u ON u.id=r.worker_id WHERE register=? "
         "AND r.visit_id IN (SELECT id FROM visits WHERE removed_at IS NULL)")
    args: list[Any] = [register]
    if worker_id:
        q += " AND r.worker_id=?"; args.append(worker_id)
    q += " ORDER BY r.created_at DESC LIMIT ?"; args.append(limit)
    return [_row(r) for r in db().execute(q, args).fetchall()]


# ---------------------------------------------------------------- alerts

# ---------------------------------------------------------------- edits and removals
# Voice and screens propose a change; the worker taps Save. Every change is logged in `changes`.
# A removed visit is hidden, not erased: its register lines, alert and vitals drop out of lists,
# while the row and its reason stay for the supervisor to see and restore.

REMOVE_REASONS = ("mistake", "duplicate", "wrong_woman")
EDITABLE = {"name": 80, "address": 160}


def _clean(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]



def _log_change(conn: sqlite3.Connection, worker_id: str, kind: str, target: str, detail: dict, by: str,
                client_id: str | None = None) -> None:
    conn.execute("INSERT INTO changes (id,worker_id,kind,target,detail,by,at,client_id) VALUES (?,?,?,?,?,?,?,?)", (
        "c_" + uuid.uuid4().hex[:12], worker_id, kind, target, json.dumps(detail, ensure_ascii=False), by, iso(), client_id))


def _seen(conn: sqlite3.Connection, client_id: str | None) -> str | None:
    """Target of the change already applied under this client_id, or None. A retry from an offline phone changes nothing."""
    if not client_id:
        return None
    r = conn.execute("SELECT target FROM changes WHERE client_id=?", (client_id,)).fetchone()
    return r["target"] if r else None


class Conflict(Exception):
    """Someone changed a field since this phone last saw it. Nothing in the request is applied."""

    def __init__(self, conflicts: list[dict], current: dict):
        super().__init__("changed elsewhere")
        self.conflicts = conflicts
        self.current = current


def similar_beneficiaries(worker_id: str, name: str | None) -> list[dict]:
    """People on this worker's list who share the first word of the name, or contain it."""
    key = _norm(name)
    if not key:
        return []
    first = key.split()[0]
    out = []
    for b in list_beneficiaries(worker_id):
        for cand in (_norm(b["name"]), _norm(b["name_latin"])):
            if cand and (cand.split()[:1] == [first] or key in cand or cand in key):
                out.append(b)
                break
    return out


class Duplicate(Exception):
    """The name looks like someone already on the list. Saved only when the worker says it is a new person."""

    def __init__(self, similar: list[dict]):
        super().__init__("similar names found")
        self.similar = similar



def add_beneficiary(worker_id: str, fields: dict, by: str, force: bool = False, client_id: str | None = None) -> dict | None:
    name = _clean(fields.get("name"), EDITABLE["name"])
    if not name:
        raise ValueError("name is required")
    kind = fields.get("kind")
    if kind not in ("pregnant", "child"):
        raise ValueError("kind must be pregnant or child")
    address = _clean(fields.get("address"), EDITABLE["address"]) or None
    with _lock:
        seen = _seen(db(), client_id)
    if seen:
        return get_beneficiary(seen)
    similar = similar_beneficiaries(worker_id, name)
    if similar and not force:
        raise Duplicate(similar)
    with _lock:
        conn = db()
        seen = _seen(conn, client_id)  # checked again under the lock, so a concurrent retry adds no second person
        if seen:
            return get_beneficiary(seen)
        when = now()
        b = _create_beneficiary(worker_id, {"patient_name": name, "beneficiary_type": kind, "address": address}, when)
        updates: dict[str, Any] = {}
        if kind == "pregnant" and fields.get("pregnancy_months") is not None:
            updates |= {"pregnancy_months": float(fields["pregnancy_months"]), "months_recorded_on": when.date().isoformat()}
        if kind == "child" and fields.get("child_age_months") is not None:
            updates["child_age_months"] = float(fields["child_age_months"])
        if updates:
            conn.execute("UPDATE beneficiaries SET " + ",".join(f"{k}=?" for k in updates) + " WHERE id=?",
                         (*updates.values(), b["id"]))
        _log_change(conn, worker_id, "add_person", b["id"], {"name": name, "kind": kind, "address": address}, by, client_id)
        conn.commit()
    return get_beneficiary(b["id"])



def update_beneficiary(worker_id: str, bid: str, changes: dict, by: str, base: dict | None = None,
                       client_id: str | None = None) -> dict | None:
    """Change a name or address. `base` holds the values this phone last saw: if the record has moved on,
    the whole change is refused with Conflict and nothing is written. Returns None if the person is not on this worker's list."""
    with _lock:
        conn = db()
        seen = _seen(conn, client_id)
        if seen:
            return get_beneficiary(seen)
        b = _row(conn.execute("SELECT * FROM beneficiaries WHERE id=? AND worker_id=?", (bid, worker_id)).fetchone())
        if not b:
            return None
        applied: dict[str, dict] = {}
        conflicts: list[dict] = []
        for field, limit in EDITABLE.items():
            if field not in changes:
                continue
            new = _clean(changes[field], limit) or None
            if field == "name" and not new:
                raise ValueError("name cannot be empty")
            cur = b.get(field)
            if new == cur:
                continue  # already this value (for example, another phone made the same change)
            if base is not None and field in base and (base[field] or None) != (cur or None):
                conflicts.append({"field": field, "current": cur, "incoming": new, "base": base[field]})
                continue
            applied[field] = {"old": cur, "new": new}
        if conflicts:
            raise Conflict(conflicts, {f: b.get(f) for f in EDITABLE} | {"version": b.get("version")})
        if applied:
            conn.execute("UPDATE beneficiaries SET " + ",".join(f"{k}=?" for k in applied) +
                         ", version=COALESCE(version,1)+1 WHERE id=?",
                         (*[v["new"] for v in applied.values()], bid))
        if applied or client_id:
            _log_change(conn, worker_id, "edit_person", bid, applied, by, client_id)
        conn.commit()
    return get_beneficiary(bid)


def _refresh_beneficiary(conn: sqlite3.Connection, bid: str) -> None:
    """Match the beneficiary's last visit and pregnancy months to the visits that remain."""
    rows = conn.execute("SELECT fields, created_at FROM visits WHERE beneficiary_id=? AND removed_at IS NULL "
                        "ORDER BY created_at DESC", (bid,)).fetchall()
    updates: dict[str, Any] = {"last_visit_at": rows[0]["created_at"] if rows else None,
                               "pregnancy_months": None, "months_recorded_on": None}
    for r in rows:
        f = json.loads(r["fields"])
        if f.get("pregnancy_months"):
            updates |= {"pregnancy_months": f["pregnancy_months"], "months_recorded_on": r["created_at"][:10]}
            break
    conn.execute("UPDATE beneficiaries SET " + ",".join(f"{k}=?" for k in updates) + " WHERE id=?",
                 (*updates.values(), bid))



def remove_visit(worker_id: str, vid: str, reason: str, by: str, client_id: str | None = None) -> dict | None:
    """Hide a visit from the registers and close its referral. Returns None if it is not this worker's live visit."""
    if reason not in REMOVE_REASONS:
        raise ValueError("reason must be one of: " + ", ".join(REMOVE_REASONS))
    with _lock:
        conn = db()
        if _seen(conn, client_id):
            return get_visit(vid)
        v = _row(conn.execute("SELECT * FROM visits WHERE id=? AND worker_id=? AND removed_at IS NULL",
                              (vid, worker_id)).fetchone())
        if not v:
            return None
        conn.execute("UPDATE visits SET removed_at=?, removed_by=?, removed_reason=? WHERE id=?", (iso(), by, reason, vid))
        _refresh_beneficiary(conn, v["beneficiary_id"])
        _log_change(conn, worker_id, "remove_visit", vid, {"reason": reason, "beneficiary_id": v["beneficiary_id"]}, by, client_id)
        conn.commit()
    return get_visit(vid)


def restore_visit(vid: str, by: str) -> dict | None:
    with _lock:
        conn = db()
        v = _row(conn.execute("SELECT * FROM visits WHERE id=? AND removed_at IS NOT NULL", (vid,)).fetchone())
        if not v:
            return None
        conn.execute("UPDATE visits SET removed_at=NULL, removed_by=NULL, removed_reason=NULL WHERE id=?", (vid,))
        _refresh_beneficiary(conn, v["beneficiary_id"])
        _log_change(conn, v["worker_id"], "restore_visit", vid, {}, by)
        conn.commit()
    return get_visit(vid)


def list_removed(worker_id: str | None = None) -> list[dict]:
    q = ("SELECT v.*, b.name AS beneficiary_name, u.name AS worker_name FROM visits v "
         "JOIN beneficiaries b ON b.id=v.beneficiary_id JOIN users u ON u.id=v.worker_id WHERE v.removed_at IS NOT NULL")
    args: list[Any] = []
    if worker_id:
        q += " AND v.worker_id=?"; args.append(worker_id)
    q += " ORDER BY v.removed_at DESC"
    return [_row(r) for r in db().execute(q, args).fetchall()]


def list_alerts(worker_id: str | None = None, status: str | None = None) -> list[dict]:
    q = ("SELECT a.*, b.name AS beneficiary_name, b.phone AS beneficiary_phone, b.village, u.name AS worker_name, "
         "u.phone AS worker_phone, v.fields AS fields FROM alerts a JOIN beneficiaries b ON b.id=a.beneficiary_id "
         "JOIN users u ON u.id=a.worker_id JOIN visits v ON v.id=a.visit_id WHERE v.removed_at IS NULL")
    args: list[Any] = []
    if worker_id:
        q += " AND a.worker_id=?"; args.append(worker_id)
    if status == "active":
        q += " AND a.status!='resolved'"
    elif status:
        q += " AND a.status=?"; args.append(status)
    q += " ORDER BY CASE a.status WHEN 'open' THEN 0 WHEN 'contacted' THEN 1 WHEN 'referred' THEN 2 ELSE 3 END, a.created_at DESC"
    return [_row(r) for r in db().execute(q, args).fetchall()]


def update_alert(alert_id: str, status: str, by: str, note: str = "") -> dict | None:
    if status not in ("open", "contacted", "referred", "resolved"):
        raise ValueError("invalid status")
    with _lock:
        a = _row(db().execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone())
        if not a:
            return None
        history = a["history"] + [{"status": status, "at": iso(), "by": by, "note": note}]
        db().execute("UPDATE alerts SET status=?, history=?, updated_at=? WHERE id=?",
                     (status, json.dumps(history, ensure_ascii=False), iso(), alert_id))
        db().commit()
    return next((x for x in list_alerts() if x["id"] == alert_id), None)


# ---------------------------------------------------------------- planning

def visit_interval_days(b: dict) -> int:
    if b["kind"] == "pregnant":
        m = current_months(b) or 0
        return 7 if m >= 8 else 14 if m >= 7 else 30
    return 30


def due_today(worker_id: str) -> list[dict]:
    """Beneficiaries due a visit today, most urgent first."""
    today = date.today()
    active = {a["beneficiary_id"]: a for a in list_alerts(worker_id, "active")}
    out = []
    for b in list_beneficiaries(worker_id):
        if b["kind"] == "pregnant" and (current_months(b) or 0) >= 9.7:
            continue  # likely delivered; needs a postnatal entry instead
        last = date.fromisoformat(b["last_visit_at"][:10]) if b["last_visit_at"] else None
        due = (last + timedelta(days=visit_interval_days(b))) if last else today
        reason = None
        if b["id"] in active and last and last < today:
            reason, priority = "referral_followup", 0
        elif due <= today:
            reason, priority = ("overdue" if (today - due).days > 3 else "due"), 1
        if reason:
            out.append({"beneficiary": b, "reason": reason, "priority": priority,
                        "days_overdue": max(0, (today - due).days), "last_visit": b["last_visit_at"]})
    return sorted(out, key=lambda x: (x["priority"], -x["days_overdue"]))


def worker_stats(worker_id: str) -> dict:
    start = datetime.combine(date.today(), datetime.min.time()).astimezone().astimezone(timezone.utc)
    today_visits = list_visits(worker_id, since=iso(start))
    week_start = iso(start - timedelta(days=6))

    def entries_since(since: str) -> int:
        return db().execute("SELECT COUNT(*) FROM register_entries r JOIN visits v ON v.id=r.visit_id "
                            "WHERE r.worker_id=? AND v.created_at>=? AND v.source NOT LIKE 'seed%' AND v.removed_at IS NULL",
                            (worker_id, since)).fetchone()[0]

    def visits_since(since: str) -> int:
        return db().execute("SELECT COUNT(*) FROM visits WHERE worker_id=? AND created_at>=? AND source NOT LIKE 'seed%' AND removed_at IS NULL",
                            (worker_id, since)).fetchone()[0]

    e_today, e_week = entries_since(iso(start)), entries_since(week_start)
    return {
        "visits_today": len(today_visits),
        "entries_today": e_today,
        "minutes_saved_today": minutes_saved(e_today, visits_since(iso(start))),
        "minutes_saved_week": minutes_saved(e_week, visits_since(week_start)),
        "active_alerts": len(list_alerts(worker_id, "active")),
        "due_today": len(due_today(worker_id)),
        "beneficiaries": len(list_beneficiaries(worker_id)),
    }


def reset() -> None:
    global _db
    with _lock:
        if _db is not None:
            _db.close()
            _db = None
        if DB_PATH.exists():
            DB_PATH.unlink()
        db()


# ---------------------------------------------------------------- memory across visits

def bp_history(bid: str, before: str | None = None) -> list[dict]:
    """Earlier visits' vitals, oldest first."""
    q = ("SELECT fields, created_at FROM visits WHERE beneficiary_id=? AND removed_at IS NULL"
         + (" AND created_at<?" if before else "") + " ORDER BY created_at")
    rows = db().execute(q, (bid, before) if before else (bid,)).fetchall()
    return [{**json.loads(r["fields"]), "at": r["created_at"]} for r in rows]


ANC_DUE = [(3, 1), (6, 2), (8, 3), (9, 4)]  # by month 3: 1 check-up, by 6: 2, by 8: 3, by 9: 4 (MoHFW minimum 4 ANC)


def expected_anc(months: float) -> int:
    return max([n for m, n in ANC_DUE if months >= m] or [0])


def care_gaps(worker_id: str | None = None) -> list[dict]:
    """Missed care that no single visit reveals: ANC check-ups, iron tablets, BP not taken, BP rising."""
    out = []
    for b in list_beneficiaries(worker_id):
        if b["kind"] != "pregnant":
            continue
        months = current_months(b) or 0
        if months >= 9.7:
            continue
        hist = bp_history(b["id"])
        gaps = []
        anc_done = sum(1 for h in hist if h.get("systolic"))
        need = expected_anc(months)
        if anc_done < need:
            gaps.append({"code": "anc", "have": anc_done, "need": need})
        ifa = sum(int(m.get("quantity") or 0) for h in hist for m in (h.get("medicines") or [])
                  if "iron" in (m.get("name") or "").lower() or "ifa" in (m.get("name") or "").lower())
        ifa_need = min(180, max(0, int(months) - 3) * 30)
        if ifa_need and ifa < ifa_need - 30:
            gaps.append({"code": "ifa", "have": ifa, "need": ifa_need})
        if hist and not hist[-1].get("systolic"):
            gaps.append({"code": "bp_missing"})
        trend = rules.bp_trend(hist)
        if trend:
            gaps.append({"code": "bp_rising", "text": trend["text"]})
        if gaps:
            gaps.sort(key=lambda g: ["bp_rising", "anc", "bp_missing", "ifa"].index(g["code"]))
            out.append({"beneficiary": {k: b[k] for k in ("id", "name", "kind", "village", "worker_id")} | {"current_months": months},
                        "gaps": gaps})
    order = {"bp_rising": 0, "anc": 1, "bp_missing": 2, "ifa": 3}
    return sorted(out, key=lambda x: min(order[g["code"]] for g in x["gaps"]))


def insights() -> dict:
    """District view for the supervisor: what is slipping, where, and with whom."""
    now_ = now()
    active = list_alerts(None, "active")
    stale = [a for a in active if (now_ - datetime.fromisoformat(a["created_at"])).total_seconds() > 48 * 3600]
    by_village: dict[str, int] = {}
    for a in active:
        by_village[a["village"] or "—"] = by_village.get(a["village"] or "—", 0) + 1
    workers = []
    for w in list_users("worker"):
        due = due_today(w["id"])
        preg = [b for b in list_beneficiaries(w["id"]) if b["kind"] == "pregnant" and (current_months(b) or 0) < 9.7]
        on_track = sum(1 for b in preg if sum(1 for h in bp_history(b["id"]) if h.get("systolic")) >= expected_anc(current_months(b) or 0))
        workers.append({"id": w["id"], "name": w["name"], "village": w["village"],
                        "overdue": sum(1 for d in due if d["reason"] == "overdue"), "due": len(due),
                        "anc_on_track": on_track, "pregnant": len(preg), "care_gaps": len(care_gaps(w["id"]))})
    return {"stale_referrals": [{"id": a["id"], "name": a["beneficiary_name"], "worker": a["worker_name"],
                                 "hours": int((now_ - datetime.fromisoformat(a["created_at"])).total_seconds() // 3600),
                                 "status": a["status"]} for a in stale],
            "by_village": sorted(({"village": k, "count": v} for k, v in by_village.items()), key=lambda x: -x["count"]),
            "workers": workers}
