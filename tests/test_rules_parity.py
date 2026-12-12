"""The phone (web/js/rules.js) and the server (rules.py) must give the same alerts for the same visit."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import pytest

os.environ.setdefault("BOLTI_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import rules  # noqa: E402

CASES = [
    {"fields": {"systolic": 165, "diastolic": 112, "symptoms": ["swelling_feet"]}},
    {"fields": {"systolic": 118, "diastolic": 76, "symptoms": ["headache"]}},
    {"fields": {"hemoglobin": 6.5, "muac_cm": 11}},
    {"fields": {"hemoglobin": 9.5, "muac_cm": 12.0}},
    {"fields": {"birth_weight_kg": 1.5}},
    {"fields": {"birth_weight_kg": 2.2}},
    {"fields": {"symptoms": ["jaundice", "fever"], "denied_symptoms": ["fever"]}},
    {"fields": {"symptoms": ["chest_indrawing"]}},
    {"fields": {"systolic": 134, "diastolic": 86},
     "history": [{"systolic": 118, "diastolic": 76}, {"systolic": 126, "diastolic": 80}]},
    {"fields": {"weight_kg": 5.2, "at": "2026-12-06"}, "kind": "child", "age_months": 4,
     "history": [{"weight_kg": 5.6, "at": "2026-11-01"}]},
    {"fields": {"weight_kg": 5.3, "at": "2026-12-01"}, "kind": "child", "age_months": 5,
     "history": [{"weight_kg": 5.2, "at": "2026-11-01"}]},
    {"fields": {"weight_kg": 9.0, "at": "2026-12-01"}, "kind": "child", "age_months": 20,
     "history": [{"weight_kg": 9.0, "at": "2026-11-01"}]},
    {"fields": {"weight_kg": 5.3, "at": "2026-12-01"}, "kind": "child", "age_months": 4,
     "history": [{"weight_kg": 5.6, "at": "2026-11-01"}]},
]

JS = """
import { evaluateWithHistory, setRulesForTest } from %r;
import { readFileSync } from 'node:fs';
setRulesForTest(JSON.parse(readFileSync(%r)));
const cases = JSON.parse(readFileSync(process.argv[2]));
console.log(JSON.stringify(cases.map(c => evaluateWithHistory(c.fields, c.history || [], c.kind || null, c.age_months ?? null))));
"""


def py_result(c):
    return rules.evaluate_with_history(c["fields"], c.get("history", []), c.get("kind"), c.get("age_months"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_phone_and_server_rules_agree():
    with tempfile.TemporaryDirectory() as d:
        cases_file = Path(d) / "cases.json"
        cases_file.write_text(json.dumps(CASES))
        script = Path(d) / "run.mjs"
        script.write_text(JS % ((ROOT / "web/js/rules.js").as_uri(), str(ROOT / "shared/danger_rules.json")))
        out = subprocess.run(["node", str(script), str(cases_file)], capture_output=True, text=True, check=True).stdout
    js = json.loads(out)
    for c, j in zip(CASES, js):
        p = py_result(c)
        assert j["level"] == p["level"], (c, j["level"], p["level"])
        assert sorted(r["code"] for r in j["reasons"]) == sorted(r["code"] for r in p["reasons"]), c
        jt = {r["code"]: r["text"] for r in j["reasons"]}
        for r in p["reasons"]:
            # 11 and 11.0 are the same reading; only compare the words and the numbers' values
            norm = lambda t: {l: re.sub(r"(\d)\.0\b", r"\1", x) for l, x in t.items()}
            assert norm(jt[r["code"]]) == norm(r["text"]), (c, r["code"])
