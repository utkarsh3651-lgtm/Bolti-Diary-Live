"""Voice actions: tools that drive the app in the worker's browser. The server checks the arguments, then asks the
browser to carry the action out and waits for its answer.
Run with: python -m pytest tests/test_voice_actions.py -q
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "actions.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import live, seed, store  # noqa: E402

seed.seed()

CLIENT = {"current_screen", "go_to", "open_person", "go_back", "read_screen", "set_language", "approve_card", "discard_card",
          "open_register", "download_register", "download_hmis", "look_at_screen", "press_control", "type_into",
          "card_set", "card_remove"}


def test_every_action_tool_is_declared_and_marked_for_the_browser():
    record = {d["name"] for d in live.declarations("record")}
    assert CLIENT <= record
    assert {n for n, e in live._TOOLS.items() if e.get("client")} == CLIENT


def test_approve_and_discard_are_not_on_the_read_only_screen():
    ask = {d["name"] for d in live.declarations("ask")}
    assert not ask & {"approve_card", "discard_card"}
    assert {"current_screen", "go_to", "open_person", "go_back", "read_screen", "set_language"} <= ask


def test_go_to_checks_the_screen_name():
    res, ok, _ = live.run_tool("go_to", {"screen": "referrals"}, "w_asha")
    assert ok and res["route"] == "#/alerts"
    res, ok, _ = live.run_tool("go_to", {"screen": "settings"}, "w_asha")
    assert not ok and "screens" in res


def test_open_person_finds_her_page_and_refuses_strangers():
    res, ok, _ = live.run_tool("open_person", {"name": "Sunita"}, "w_asha")
    assert ok and res["route"].startswith("#/b/") and "Sunita" in res["name"]
    res, ok, _ = live.run_tool("open_person", {"name": "Nobody Here"}, "w_asha")
    assert not ok
    # another worker's person is not reachable
    res, ok, _ = live.run_tool("open_person", {"name": "Sunita"}, "w_kavita")
    assert not ok


def test_set_language_only_accepts_supported_languages():
    res, ok, _ = live.run_tool("set_language", {"language": "mr"}, "w_asha")
    assert ok and res["language"] == "mr"
    res, ok, _ = live.run_tool("set_language", {"language": "fr"}, "w_asha")
    assert not ok


def test_approve_card_rejects_a_made_up_reason_and_passes_confirmation_on():
    res, ok, _ = live.run_tool("approve_card", {"reason": "because"}, "w_asha")
    assert not ok
    res, ok, _ = live.run_tool("approve_card", {"reason": "duplicate", "confirmed": True}, "w_asha")
    assert ok and res["reason"] == "duplicate" and res["confirmed"] is True
    res, ok, _ = live.run_tool("approve_card", {}, "w_asha")
    assert ok and res["confirmed"] is False


def test_prompt_teaches_confirmation_and_read_back():
    p = live.system_prompt({"name": "Asha Devi", "village": "Rampur"}, "record")
    assert "CONTROLS." in p and "approve_card" in p and "current_screen" in p
    assert "until she has tapped" in p and "read it back" in p


class FakeWs:
    """Answers each action the way the browser would."""
    def __init__(self, pending, answer):
        self.pending, self.answer, self.sent = pending, answer, []

    async def send_json(self, msg):
        self.sent.append(msg)
        if self.answer is not None:
            self.pending[msg["id"]].set_result(self.answer)


def test_ask_browser_waits_for_the_answer_and_cleans_up():
    async def run():
        pending = {}
        ws = FakeWs(pending, {"ok": True, "screen": "home"})
        out = await live._ask_browser(ws, pending, "navigate", {"route": "#/home"})
        assert out == {"ok": True, "screen": "home"}
        assert ws.sent[0]["type"] == "action" and ws.sent[0]["name"] == "navigate" and ws.sent[0]["args"]["route"] == "#/home"
        assert pending == {}
    asyncio.run(run())


def test_ask_browser_gives_up_if_the_screen_is_silent(monkeypatch):
    monkeypatch.setattr(live, "ACTION_TIMEOUT_S", 0.05)

    async def run():
        pending = {}
        out = await live._ask_browser(FakeWs(pending, None), pending, "read", {})
        assert out == {"error": "the screen did not answer"} and pending == {}
    asyncio.run(run())


def test_ask_browser_trims_long_text_and_bad_answers():
    async def run():
        pending = {}
        out = await live._ask_browser(FakeWs(pending, {"text": "x" * 5000}), pending, "read", {})
        assert len(out["text"]) == live.MAX_ACTION_TEXT
        pending = {}
        out = await live._ask_browser(FakeWs(pending, ["not", "a", "dict"]), pending, "read", {})
        assert "error" in out
    asyncio.run(run())
