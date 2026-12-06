"""Route tests for the Live WebSocket: sign-in, role and configuration checks.
Run with: python -m pytest tests/test_live_route.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "route.db")
os.environ["GEMINI_API_KEY"] = ""
os.environ.pop("GOOGLE_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi import WebSocketDisconnect  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app import live  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()  # runs the startup seed


def close_code(path: str) -> int:
    try:
        with client.websocket_connect(path) as ws:
            ws.receive_text()
    except WebSocketDisconnect as e:
        return e.code
    raise AssertionError("socket stayed open")


def token_for(user_id: str, pin: str) -> str:
    r = client.post("/api/login", json={"user_id": user_id, "pin": pin})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_no_valid_token_is_refused():
    assert close_code("/api/live?token=not-a-token") == 4401


def test_supervisor_cannot_open_the_worker_voice_session():
    live.PROJECT = "test-project"
    assert close_code(f"/api/live?token={token_for('s_meera', '9999')}") == 4403


def test_worker_gets_a_clear_error_when_live_is_not_configured():
    live.PROJECT = ""
    assert close_code(f"/api/live?token={token_for('w_asha', '1111')}") == 4503
