#!/usr/bin/env python3
"""Score how well Bolti turns a spoken note into the right fields and the right alert.

    python scripts/eval_extract.py                 # on-phone extractor (needs node)
    python scripts/eval_extract.py --backend gemini # Gemini extraction (needs GOOGLE_CLOUD_PROJECT and credentials)
    python scripts/eval_extract.py --verbose        # list every miss

The set is eval/visits.jsonl: each line is one utterance, the fields a person would write down for it, and the alert level
a nurse would expect. The alert level is worked out by the fixed rules from the extracted fields, so a missed symptom or a
misheard blood pressure shows up as a wrong alert. Danger-sign recall is the number to watch: a missed danger sign is the
mistake that matters most.
"""
import argparse, asyncio, json, os, subprocess, sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def load():
    return [json.loads(l) for l in (ROOT / "eval" / "visits.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def run_local():
    out = subprocess.run(["node", str(ROOT / "scripts" / "eval_local.mjs")], capture_output=True, text=True, check=True).stdout
    return {r["id"]: r for r in (json.loads(l) for l in out.splitlines() if l.strip())}


def run_gemini(cases):
    from app import agent, rules
    if not agent.ENABLED:
        sys.exit("Gemini is not configured. Set GOOGLE_CLOUD_PROJECT (and credentials) to run this backend.")

    async def one(c):
        try:
            f = await agent.extract(c["text"], c["lang"], "eval", None)
        except Exception as e:  # network, quota
            return c["id"], {"id": c["id"], "fields": {}, "risk": "none", "error": str(e)[:120]}
        return c["id"], {"id": c["id"], "fields": f, "risk": rules.evaluate(f)["level"]}

    async def all_():
        return dict(await asyncio.gather(*[one(c) for c in cases]))
    return asyncio.run(all_())


def same(key, want, got):
    if key == "symptoms":
        return set(want) == set(got or [])
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return abs(float(want) - float(got)) < 0.051
    if isinstance(want, str):
        return (got or "").strip().lower() == want.strip().lower()
    return want == got


def score(cases, results, verbose):
    by_lang = defaultdict(lambda: defaultdict(int))
    misses = []
    for c in cases:
        r = results.get(c["id"], {"fields": {}, "risk": "none"})
        lang = by_lang[c["lang"]]
        lang["cases"] += 1
        for k, want in c["expect"].items():
            lang["fields"] += 1
            if same(k, want, r["fields"].get(k)):
                lang["fields_ok"] += 1
            else:
                misses.append((c["id"], k, want, r["fields"].get(k), c["text"]))
        want_s = set(c["expect"].get("symptoms") or [])
        got_s = set(r["fields"].get("symptoms") or [])
        lang["sym_want"] += len(want_s); lang["sym_hit"] += len(want_s & got_s); lang["sym_extra"] += len(got_s - want_s)
        lang["risk_ok"] += r["risk"] == c["risk"]
        if c["risk"] == "refer":
            lang["refer_cases"] += 1; lang["refer_caught"] += r["risk"] == "refer"
        if c["risk"] != "refer" and r["risk"] == "refer":
            lang["false_refer"] += 1
            misses.append((c["id"], "risk", c["risk"], r["risk"], c["text"]))
        elif c["risk"] == "refer" and r["risk"] != "refer":
            misses.append((c["id"], "risk", "refer", r["risk"], c["text"]))
    total = defaultdict(int)
    for v in by_lang.values():
        for k, n in v.items():
            total[k] += n
    pct = lambda a, b: f"{100 * a / b:5.1f}%" if b else "   n/a"
    print(f"{'':6}{'cases':>6}{'fields right':>14}{'symptom recall':>16}{'alert level right':>19}{'danger recall':>15}{'false referrals':>17}")
    for name, v in [*sorted(by_lang.items()), ("all", total)]:
        print(f"{name:6}{v['cases']:>6}{pct(v['fields_ok'], v['fields']):>14}{pct(v['sym_hit'], v['sym_want']):>16}"
              f"{pct(v['risk_ok'], v['cases']):>19}{pct(v['refer_caught'], v['refer_cases']):>15}{v['false_refer']:>17}")
    if verbose and misses:
        print("\nMisses:")
        for m in misses:
            print(f"  {m[0]} {m[1]}: wanted {m[2]!r}, got {m[3]!r}\n      {m[4]}")
    return total


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["local", "gemini"], default="local")
    ap.add_argument("--verbose", "-v", action="store_true")
    a = ap.parse_args()
    cases = load()
    res = run_local() if a.backend == "local" else run_gemini(cases)
    print(f"Backend: {a.backend}   Cases: {len(cases)}\n")
    score(cases, res, a.verbose)
