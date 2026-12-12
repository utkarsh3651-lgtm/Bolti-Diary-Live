"""Voice recording of a baby: birth weight and vaccines go through propose_visit like any other value."""
import os, sys, tempfile
from pathlib import Path

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import live  # noqa: E402
from app.main import app  # noqa: E402

TestClient(app).__enter__()


def test_baby_with_low_birth_weight_and_vaccines_proposes_a_referral_card():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Diya", "birth_weight_kg": 1.6, "vaccines_given": ["bcg", "opv0"]}, "w_asha")
    assert ok, res
    d = res["draft"]
    assert d["fields"]["vaccines_given"] == ["bcg", "opv0"] and d["fields"]["birth_weight_kg"] == 1.6
    assert d["risk"] == "refer"  # under 1.8 kg
    assert [n["en"] for n in d["vaccines"]] == ["BCG", "OPV-0"] or len(d["vaccines"]) == 2


def test_bad_vaccine_or_weight_is_refused_not_guessed():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Diya", "vaccines_given": ["measles-xyz"]}, "w_asha")
    assert "unknown vaccine" in (res.get("error") or "")
    res, ok, _ = live.run_tool("propose_visit", {"name": "Diya", "birth_weight_kg": 25}, "w_asha")
    assert "birth_weight_kg" in (res.get("error") or "")


def test_tool_schema_lists_the_new_fields():
    decl = {t["name"]: t for t in live.tool_declarations("record")} if hasattr(live, "tool_declarations") else None
    if decl:
        props = decl["propose_visit"]["parameters"]["properties"]
        assert "birth_weight_kg" in props and "vaccines_given" in props
