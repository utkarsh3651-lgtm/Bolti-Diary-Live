"""Tests for the Live tool layer: registry, worker isolation and argument handling.
Run with: BOLTI_DB=/tmp/bolti-live-test.db python -m pytest tests/test_live_tools.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BOLTI_DB"] = str(Path(tempfile.mkdtemp()) / "live.db")
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import live, seed, store  # noqa: E402

# Every test module shares one database. Seed it if empty, and reset to the demo baseline
# (keeping the login secret) for the tests that depend on exact demo state.
seed.seed()


def fresh_demo() -> None:
    secret = store.meta("secret")
    seed.seed(force=True)
    if secret:
        store.set_meta("secret", secret)


def pregnant_names(worker_id: str) -> set[str]:
    return {b["name"] for b in store.list_beneficiaries(worker_id) if b["kind"] == "pregnant"}


def test_declarations_come_from_the_registry():
    names = {d["name"] for d in live.TOOL_DECLARATIONS}
    assert names == set(live._TOOLS)
    assert "list_pregnant_women" in names
    for decl in live.TOOL_DECLARATIONS:
        assert decl["description"]
        assert decl["parameters"]["type"] == "OBJECT"


def test_pregnant_list_matches_the_store_for_this_worker():
    res, ok, _ = live.run_tool("list_pregnant_women", {}, "w_asha")
    assert ok
    assert res["count"] == len(res["women"]) == len(pregnant_names("w_asha"))
    assert {w["name"] for w in res["women"]} == pregnant_names("w_asha")
    assert "Gita Sharma" in {w["name"] for w in res["women"]}


def test_workers_never_see_each_others_women():
    asha = {w["name"] for w in live.run_tool("list_pregnant_women", {}, "w_asha")[0]["women"]}
    kavita = {w["name"] for w in live.run_tool("list_pregnant_women", {}, "w_kavita")[0]["women"]}
    assert "Shobha Jadhav" in kavita and "Shobha Jadhav" not in asha
    assert kavita.isdisjoint(asha)


def test_unknown_tool_is_an_error_not_a_write():
    res, ok, _ = live.run_tool("delete_all_records", {}, "w_asha")
    assert not ok
    assert "unknown" in res["error"]


def test_days_argument_is_clamped_and_bad_values_fall_back():
    res, ok, _ = live.run_tool("list_recent_visits", {"days": "999"}, "w_asha")
    assert ok and res["count"] >= 0
    res, ok, _ = live.run_tool("list_recent_visits", {"days": "not a number"}, "w_asha")
    assert ok


def test_missing_name_is_rejected():
    res, ok, _ = live.run_tool("find_beneficiary_history", {}, "w_asha")
    assert not ok and res["error"]


def test_history_is_scoped_to_the_worker():
    res, ok, _ = live.run_tool("find_beneficiary_history", {"name": "Shobha"}, "w_asha")
    assert ok and res["found"] is False
    res, ok, _ = live.run_tool("find_beneficiary_history", {"name": "Meena"}, "w_asha")
    assert ok and res["found"] is True
    assert any(v["risk"] in ("refer", "watch") for v in res["visits"])


def visit_count(worker_id: str) -> int:
    return len(store.list_visits(worker_id))


def test_every_seeded_woman_has_an_address_in_the_pregnancy_list():
    res, ok, _ = live.run_tool("list_pregnant_women", {}, "w_asha")
    assert ok
    assert all(w["address"] != "not recorded" for w in res["women"])
    sunita = next(w for w in res["women"] if w["name"] == "Sunita Devi")
    assert "Government School" in sunita["address"]


def test_due_list_says_who_is_pregnant_and_where():
    fresh_demo()
    res, ok, _ = live.run_tool("list_visits_due_today", {}, "w_asha")
    assert ok and res["count"] >= 5
    by_name = {d["name"]: d for d in res["due"]}
    assert by_name["Sunita Devi"]["is_pregnant"] is True
    assert by_name["Ravi (son of Pooja)"]["is_pregnant"] is False
    assert all(d["address"] for d in res["due"])


def test_history_answers_pregnant_and_address_questions():
    res, ok, _ = live.run_tool("find_beneficiary_history", {"name": "Sunita"}, "w_asha")
    assert ok and res["is_pregnant"] is True and res["months"] and res["address"]


def test_a_different_full_name_is_not_merged_into_an_existing_woman():
    # "Sunita Kumar" is a new woman, not Sunita Devi: a visit must not land in the wrong record.
    res, ok, _ = live.run_tool("propose_visit", {"name": "Sunita Kumar", "systolic": 110, "diastolic": 70}, "w_asha")
    assert ok and res["draft"]["is_new"] is True
    assert store.find_beneficiary("w_asha", "Sunita", "Sunita") is not None  # one spoken first name still matches


def test_address_is_saved_for_a_new_woman():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Radha Address", "beneficiary_type": "pregnant",
                                                  "pregnancy_months": 2}, "w_asha")
    assert ok
    store.save_visit("w_asha", {"client_id": "addr-1", "beneficiary_id": None, "transcript": "", "language": "hi-IN",
                                "fields": {"patient_name": "Radha Address", "beneficiary_type": "pregnant",
                                           "pregnancy_months": 2, "address": "House 1, Test lane"},
                                "source": "test"})
    found, ok, _ = live.run_tool("find_beneficiary_history", {"name": "Radha Address"}, "w_asha")
    assert ok and found["address"] == "House 1, Test lane"


def test_propose_writes_nothing_until_the_worker_saves():
    before = visit_count("w_asha")
    res, ok, _ = live.run_tool("propose_visit", {"name": "Meena Bai", "systolic": 152, "diastolic": 98,
                                                  "symptoms": ["severe_headache"]}, "w_asha")
    assert ok and res["draft"]["risk"] == "refer"
    assert visit_count("w_asha") == before


def test_propose_matches_an_existing_woman():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Sunita", "systolic": 116, "diastolic": 76}, "w_asha")
    assert ok and not res["draft"]["is_new"] and res["draft"]["beneficiary_id"]


def test_propose_marks_a_new_woman_and_keeps_safe_values():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Radha Test", "beneficiary_type": "pregnant",
                                                  "pregnancy_months": 3, "systolic": 110, "diastolic": 70}, "w_asha")
    assert ok and res["draft"]["is_new"] and res["draft"]["risk"] == "none"
    assert res["draft"]["fields"]["pregnancy_months"] == 3


def test_propose_rejects_bad_values_instead_of_guessing():
    for args in ({"name": "Sunita", "systolic": 900},
                 {"name": "Sunita", "symptoms": ["alien_symptom"]},
                 {"name": "Sunita", "medicines": [{"name": "Iron", "quantity": "lots"}]},
                 {"systolic": 120}):
        res, ok, _ = live.run_tool("propose_visit", args, "w_asha")
        assert not ok and res["error"], args


def test_saved_draft_goes_through_the_normal_save_and_rules():
    res, ok, _ = live.run_tool("propose_visit", {"name": "Radha Test", "beneficiary_type": "pregnant",
                                                  "pregnancy_months": 3, "systolic": 150, "diastolic": 96}, "w_asha")
    assert ok
    draft = res["draft"]
    before = visit_count("w_asha")
    saved = store.save_visit("w_asha", {"client_id": "test-" + draft["name"] + "-1", "beneficiary_id": draft["beneficiary_id"],
                                        "transcript": "", "language": "hi-IN", "fields": draft["fields"],
                                        "source": "voice+live"})
    assert visit_count("w_asha") == before + 1
    assert saved["risk"]["level"] == "refer"  # the server re-runs the rules, it does not trust the draft


def test_summary_counts_match_the_store():
    fresh_demo()
    res, ok, _ = live.run_tool("worker_summary", {}, "w_asha")
    assert ok
    assert res["pregnant_women"] == len(pregnant_names("w_asha"))
    assert res["open_referrals"] >= 1  # Meena's seeded high-BP visit raises an alert


def test_results_are_stamped_with_the_date():
    res, ok, _ = live.run_tool("worker_summary", {}, "w_asha")
    assert ok and res["as_of"]


def test_system_prompt_is_grounded_in_the_worker():
    prompt = live.system_prompt({"name": "Asha Devi", "village": "Rampur"}, "record")
    assert "Asha Devi" in prompt and "Rampur" in prompt
    assert "propose_visit" in prompt and "until she has tapped" in prompt
    ask = live.system_prompt({"name": "Asha Devi", "village": "Rampur"}, "ask")
    assert "propose_visit" not in ask and "Speak screen" in ask
