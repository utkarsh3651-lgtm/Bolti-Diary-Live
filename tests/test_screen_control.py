"""Registers, downloads and screen control by voice: the server checks the arguments, the browser carries them out.
Run with: python -m pytest tests/test_screen_control.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "screen.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import live, persona, seed, store  # noqa: E402

seed.seed()


def test_new_tools_are_declared_and_write_ones_stay_off_the_read_only_screen():
    ask = {d["name"] for d in live.declarations("ask")}
    record = {d["name"] for d in live.declarations("record")}
    new = {"open_register", "download_register", "download_hmis", "look_at_screen", "press_control", "type_into"}
    assert new <= record
    assert {"open_register", "download_register", "download_hmis", "look_at_screen"} <= ask
    assert not ask & {"press_control", "type_into"}


def test_every_register_can_be_opened_and_downloaded():
    for name in store.REGISTERS:
        res, ok, _ = live.run_tool("open_register", {"register": name}, "w_asha")
        assert ok and res["route"] == f"#/registers/{name}"
        res, ok, _ = live.run_tool("download_register", {"register": name}, "w_asha")
        assert ok and res["url"] == f"/api/registers/{name}?format=csv" and res["filename"].endswith(".csv")
    res, ok, _ = live.run_tool("open_register", {"register": "hmis"}, "w_asha")
    assert ok and res["route"] == "#/registers/hmis"


def test_unknown_registers_are_refused():
    for tool in ("open_register", "download_register"):
        res, ok, _ = live.run_tool(tool, {"register": "../../etc/passwd"}, "w_asha")
        assert not ok and "registers" in res
    res, ok, _ = live.run_tool("download_register", {"register": "hmis"}, "w_asha")
    assert not ok  # the monthly summary has its own tool


def test_hmis_download_checks_the_month():
    res, ok, _ = live.run_tool("download_hmis", {}, "w_asha")
    assert ok and res["url"] == "/api/reports/hmis?format=csv"
    res, ok, _ = live.run_tool("download_hmis", {"month": "2026-11"}, "w_asha")
    assert ok and res["url"].endswith("month=2026-11") and "2026-11" in res["filename"]
    for bad in ("2026-13", "November", "2026-1", "2026-11&x=1", "../2026"):
        res, ok, _ = live.run_tool("download_hmis", {"month": bad}, "w_asha")
        assert not ok, bad


def test_press_and_type_need_a_control_id_from_the_screen():
    for tool, extra in (("press_control", {}), ("type_into", {"text": "x"})):
        for bad in ("", "3", "c", "c1000", "button", "c3; drop"):
            _, ok, _ = live.run_tool(tool, {"control": bad, **extra}, "w_asha")
            assert not ok, (tool, bad)
        res, ok, _ = live.run_tool(tool, {"control": "c3", **extra}, "w_asha")
        assert ok and res["control"] == "c3"


def test_press_carries_the_confirmation_flag_through():
    res, ok, _ = live.run_tool("press_control", {"control": "c2"}, "w_asha")
    assert ok and res["confirmed"] is False
    res, ok, _ = live.run_tool("press_control", {"control": "c2", "confirmed": True}, "w_asha")
    assert ok and res["confirmed"] is True


def test_prompt_explains_screen_control_and_its_limits():
    p = live.system_prompt({"name": "Asha Devi", "village": "Rampur"}, "record")
    assert "SCREEN CONTROL" in p and "look_at_screen" in p and "press_control" in p
    assert "needs_clear_yes" in p and "sign-in screen" in p and "PIN or password" in p


def test_tool_names_are_caught_if_bolti_says_them_aloud():
    for text in ("I use look_at_screen and press_control.", "I call download_register.", "then open_person"):
        assert persona.leaks(text), text
    assert not persona.leaks("Opening the ANC register now. Say yes to download it.")
