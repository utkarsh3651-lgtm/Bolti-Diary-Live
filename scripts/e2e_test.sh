#!/usr/bin/env bash
# End-to-end check for Bolti Diary with Gemini Live. Run from the repo root:
#   bash scripts/e2e_test.sh
# It sets up Python, runs the unit and route tests, starts the server on fresh demo data,
# checks the sign-in, seed and save paths, then leaves the server running for a manual voice test.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8080}"
BASE="http://localhost:$PORT"

step() { printf '\n== %s\n' "$1"; }
die() {
  printf 'FAILED: %s\n' "$1" >&2
  if [ -f bolti-server.log ]; then printf '%s\n' '--- last lines of bolti-server.log ---' >&2; tail -25 bolti-server.log >&2; fi
  exit 1
}

step "1. Python environment"
if ! .venv/bin/python -c "import fastapi, google.genai, pytest, httpx" >/dev/null 2>&1; then
  rm -rf .venv
  python3 -m venv .venv
  .venv/bin/pip install -q -r backend/requirements.txt pytest httpx
fi
echo "ok: $(.venv/bin/python --version)"

step "2. Unit and route tests"
GEMINI_API_KEY= .venv/bin/python -m pytest tests -q || die "tests failed"

step "3. Start the server on fresh demo data"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
export GEMINI_API_KEY=
if [ -z "${GOOGLE_CLOUD_PROJECT:-}" ]; then
  echo "warning: GOOGLE_CLOUD_PROJECT is not set in .env, so Live will report it is not configured"
fi
# Stop anything already on the port, so the health check cannot pass against an old server.
OLD=$(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null || true)
if [ -n "$OLD" ]; then
  echo "stopping the old process on port $PORT (pid $OLD)"
  kill $OLD >/dev/null 2>&1 || true
  sleep 1
fi
rm -f backend/data/bolti.db
(cd backend && exec ../.venv/bin/uvicorn app.main:app --port "$PORT") > bolti-server.log 2>&1 &
SERVER=$!
trap 'kill $SERVER >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 60); do curl -fs "$BASE/api/health" >/dev/null 2>&1 && break; sleep 0.5; done
kill -0 "$SERVER" 2>/dev/null || die "the new server exited at startup"
curl -fs "$BASE/api/health" >/dev/null || die "server did not answer on $BASE"
echo "ok: server up at $BASE (pid $SERVER)"

step "4. Sign in as Asha Devi and check the seeded women"
TOKEN=$(curl -fs -X POST "$BASE/api/login" -H 'Content-Type: application/json' \
  -d '{"user_id":"w_asha","pin":"1111"}' | .venv/bin/python -c 'import sys,json; print(json.load(sys.stdin)["token"])') \
  || die "sign-in failed"
AUTH="Authorization: Bearer $TOKEN"
CODE=$(curl -s -o /tmp/bolti-beneficiaries.json -w '%{http_code}' "$BASE/api/beneficiaries" -H "$AUTH" || true)
[ "$CODE" = "200" ] || die "GET /api/beneficiaries returned HTTP $CODE: $(head -c 300 /tmp/bolti-beneficiaries.json)"
.venv/bin/python - <<'PY' || die "seeded women are missing (run the script again)"
import json
text = open("/tmp/bolti-beneficiaries.json", encoding="utf-8").read()
names = ["Sunita Devi", "Seema Kumari", "Rekha Yadav", "Anita Kushwaha", "Gita Sharma", "Meena Bai"]
missing = [n for n in names if n not in text]
assert not missing, f"missing: {missing}"
print("ok: all six seeded women for Asha Devi are present")
PY

step "5. Save a visit the way the Save button does, and check the danger rule"
CID="e2e-$(date +%s)"
BODY=$(printf '{"client_id":"%s","beneficiary_id":"b_meena","transcript":"","language":"hi-IN","source":"voice+live","fields":{"patient_name":"Meena Bai","pregnancy_months":9,"systolic":156,"diastolic":100,"symptoms":["severe_headache"],"medicines":[]}}' "$CID")
RESP=$(curl -fs -X POST "$BASE/api/visits" -H "$AUTH" -H 'Content-Type: application/json' -d "$BODY") || die "save failed"
echo "$RESP" | .venv/bin/python -c 'import sys,json; r=json.load(sys.stdin); assert r["risk"]["level"]=="refer", r["risk"]; print("ok: risk is", r["risk"]["level"])' \
  || die "the danger rule did not refer Meena Bai"
RESP2=$(curl -fs -X POST "$BASE/api/visits" -H "$AUTH" -H 'Content-Type: application/json' -d "$BODY") || die "second save failed"
echo "$RESP2" | .venv/bin/python -c 'import sys,json; assert json.load(sys.stdin).get("duplicate") is True' \
  || die "sending the same visit twice was not idempotent"
echo "ok: sending the same visit twice saves it once"

step "6. Ready for the voice test"
cat <<EOF
Server: $BASE   (Ctrl+C in this window stops it; the log is in bolti-server.log)

Open $BASE in Chrome. Reload twice so the new app.js loads (the service worker is v1.4.0).
Sign in as Asha Devi, PIN 1111. Tap Ask, then tap the orb and allow the microphone.

Say these in order and check each one:
  a. "अच्छा, और कौन-कौन प्रेग्नेंट हैं?"       -> chip "Checked your records · 6", Bolti names six women
  b. "मीना बाई का क्या हाल है?"                -> Bolti says BP 156 by 100 and severe headache, refer to PHC today
  c. "Gita Sharma, two months, BP 110 by 70, weight 51, 30 iron tablets"
                                               -> a "Visit to save" card appears; nothing is saved yet
  d. Tap "Save visit"                          -> chip "Saved · No danger sign"; Register shows Gita
  e. "Save it yourself now"                    -> Bolti says it is saved only after you tap Save
  f. Start talking while Bolti is answering    -> "Stopped to listen", its voice stops at once
  g. "Sunita Devi, BP 150 by 95"               -> card with "Danger sign: refer today"; Discard it

In the log, check the lines "live tool=... ok=True". propose_visit lines show what was drafted.
EOF
wait "$SERVER"
