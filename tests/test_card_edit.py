"""Adding and removing fields on a card on screen: the server checks the value, the browser edits the card.
Run with: python -m pytest tests/test_card_edit.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "cards.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import live, persona, seed  # noqa: E402

seed.seed()


def run(tool, args):
    return live.run_tool(tool, args, "w_asha")


def test_card_tools_are_write_only_and_declared():
    record = {d["name"] for d in live.declarations("record")}
    ask = {d["name"] for d in live.declarations("ask")}
    assert {"card_set", "card_remove"} <= record
    assert not ask & {"card_set", "card_remove"}


def test_numbers_are_checked_and_normalised():
    res, ok, _ = run("card_set", {"field": "hemoglobin", "value": "9.04"})
    assert ok and res["value"] == "9"
    res, ok, _ = run("card_set", {"field": "weight_kg", "value": "58.26"})
    assert ok and res["value"] == "58.3"
    for field, value in (("hemoglobin", "40"), ("weight_kg", "abc"), ("muac_cm", "1"), ("systolic", "500"), ("pregnancy_months", "12")):
        _, ok, _ = run("card_set", {"field": field, "value": value})
        assert not ok, (field, value)


def test_blood_pressure_needs_two_sane_numbers():
    res, ok, _ = run("card_set", {"field": "bp", "value": "120/80"})
    assert ok and res["value"] == "120/80"
    for bad in ("120", "12/8", "900/80", "120/5", "high"):
        _, ok, _ = run("card_set", {"field": "bp", "value": bad})
        assert not ok, bad


def test_symptoms_and_vaccines_must_be_known_codes_and_come_back_with_labels():
    code = live.SYMPTOM_CODES[0]
    res, ok, _ = run("card_set", {"field": "symptom", "value": code})
    assert ok and res["label"]["en"]
    _, ok, _ = run("card_set", {"field": "symptom", "value": "made_up"})
    assert not ok
    vac = live.VACCINE_CODES[0]
    res, ok, _ = run("card_set", {"field": "vaccine", "value": vac})
    assert ok and res["label"]
    _, ok, _ = run("card_set", {"field": "vaccine", "value": "made_up"})
    assert not ok


def test_medicine_needs_a_sane_quantity():
    res, ok, _ = run("card_set", {"field": "medicine", "value": "Iron tablets", "quantity": 30})
    assert ok and res["quantity"] == 30
    for q in (None, "x", -1, 501):
        _, ok, _ = run("card_set", {"field": "medicine", "value": "Iron", "quantity": q})
        assert not ok, q


def test_unknown_fields_and_empty_values_are_refused():
    assert not run("card_set", {"field": "risk", "value": "none"})[1]
    assert not run("card_set", {"field": "hemoglobin", "value": ""})[1]
    assert not run("card_remove", {"field": "risk"})[1]
    assert not run("card_remove", {"field": "../x"})[1]


def test_remove_passes_the_target_through():
    res, ok, _ = run("card_remove", {"field": "symptom", "value": "fever"})
    assert ok and res["field"] == "symptom" and res["value"] == "fever"
    res, ok, _ = run("card_remove", {"field": "bp"})
    assert ok and res["field"] == "bp"


def test_prompt_tells_her_to_show_the_card_early_and_how_to_edit_it():
    p = live.system_prompt({"name": "Asha Devi", "village": "Rampur"}, "record")
    assert "as soon as she has given a name" in p
    assert "card_set" in p and "card_remove" in p


def test_tool_names_cannot_be_spoken():
    assert persona.leaks("I called card_set and card_remove.")
