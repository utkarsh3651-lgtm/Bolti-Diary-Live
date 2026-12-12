"""Durable storage for Cloud Run: snapshot the SQLite register to a Cloud Storage bucket and restore it on start.

Cloud Run instances lose local files when they restart. With BOLTI_GCS_BUCKET set:
  - on start, if there is no local database, the latest snapshot is downloaded;
  - while running, a snapshot is uploaded every BOLTI_SNAPSHOT_MINUTES (default 5) whenever data has changed,
    and once more when the server stops.
Run with --max-instances 1: two instances would each write their own snapshot and the later upload would win.
Between snapshots a crash can lose the last few minutes of changes. For several instances or no loss window, use a
database service instead; this is the smallest step that keeps a demo or a one-PHC pilot from losing its data.
The service account needs roles/storage.objectAdmin on the bucket.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("bolti.snapshot")

BUCKET = os.environ.get("BOLTI_GCS_BUCKET", "").strip()
OBJECT = os.environ.get("BOLTI_GCS_OBJECT", "bolti/bolti.db").strip()
INTERVAL_SECONDS = max(30, int(os.environ.get("BOLTI_SNAPSHOT_MINUTES", "5")) * 60)

_bucket_factory: Callable[[], Any] | None = None  # tests supply a fake bucket here
_stop = threading.Event()
_thread: threading.Thread | None = None
_last_changes = -1


def enabled() -> bool:
    return bool(BUCKET) or _bucket_factory is not None


def configure(bucket_factory: Callable[[], Any] | None) -> None:
    global _bucket_factory, _last_changes
    _bucket_factory = bucket_factory
    _last_changes = -1


def _bucket():
    if _bucket_factory:
        return _bucket_factory()
    from google.cloud import storage  # installed with google-adk
    return storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None).bucket(BUCKET)


def restore_if_missing(db_path: Path) -> bool:
    """Download the latest snapshot when there is no local database. Returns True if one was restored."""
    if not enabled() or db_path.exists():
        return False
    try:
        blob = _bucket().blob(OBJECT)
        if not blob.exists():
            log.info("no snapshot in the bucket yet; starting with a new database")
            return False
        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = db_path.with_suffix(".restore")
        blob.download_to_filename(str(tmp))
        check = sqlite3.connect(tmp)  # refuse a damaged file rather than start on it
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            check.close()
        if not ok:
            tmp.unlink(missing_ok=True)
            log.error("the snapshot failed its integrity check; starting with a new database")
            return False
        os.replace(tmp, db_path)
        log.info("restored the register from the snapshot")
        return True
    except Exception as e:
        log.error("could not restore the snapshot: %s", e)
        return False


def snapshot_now(conn: sqlite3.Connection, lock: threading.RLock, force: bool = False) -> bool:
    """Upload a consistent copy if data changed since the last upload. Returns True if one was uploaded."""
    global _last_changes
    if not enabled():
        return False
    try:
        with lock:
            if not force and conn.total_changes == _last_changes:
                return False
            fd, tmp = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            dest = sqlite3.connect(tmp)
            try:
                conn.backup(dest)
            finally:
                dest.close()
            changes = conn.total_changes
        try:
            _bucket().blob(OBJECT).upload_from_filename(tmp)
        finally:
            os.unlink(tmp)
        _last_changes = changes
        return True
    except Exception as e:
        log.error("snapshot failed: %s", e)
        return False


def start(conn_getter: Callable[[], sqlite3.Connection], lock: threading.RLock) -> None:
    global _thread
    if not enabled() or (_thread and _thread.is_alive()):
        return
    _stop.clear()

    def loop() -> None:
        while not _stop.wait(INTERVAL_SECONDS):
            snapshot_now(conn_getter(), lock)

    _thread = threading.Thread(target=loop, name="bolti-snapshot", daemon=True)
    _thread.start()


def stop(conn_getter: Callable[[], sqlite3.Connection], lock: threading.RLock) -> None:
    _stop.set()
    if enabled():
        snapshot_now(conn_getter(), lock, force=True)
