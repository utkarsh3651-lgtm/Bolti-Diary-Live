<div align="center">

# Bolti Diary · बोलती डायरी

**Speak the visit. The register fills itself.**

A voice-first register for India's ASHA frontline health workers, in Hindi, Marathi and English.

[![Live demo](https://img.shields.io/badge/Live%20demo-Cloud%20Run-4285F4?style=for-the-badge&logo=googlecloud&logoColor=white)](https://bolti-diary-572928953208.asia-south1.run.app)
[![Gemini Live](https://img.shields.io/badge/Gemini%20Live-on%20Vertex%20AI-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)](https://cloud.google.com/vertex-ai/generative-ai/docs/live-api)

![Google ADK](https://img.shields.io/badge/Google%20ADK-4285F4?logo=google&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PWA](https://img.shields.io/badge/PWA-offline--first-5A0FC8)
![Languages](https://img.shields.io/badge/English%20%C2%B7%20%E0%A4%B9%E0%A4%BF%E0%A4%82%E0%A4%A6%E0%A5%80%20%C2%B7%20%E0%A4%AE%E0%A4%B0%E0%A4%BE%E0%A4%A0%E0%A5%80-ff9933)

<img src="docs/hero.jpg" alt="Bolti Diary: Home, Bolti voice conversation and Referrals screens" width="100%">

</div>

## Try it now

**Live demo: https://bolti-diary-572928953208.asia-south1.run.app**

1. Open the link on a phone or in Chrome.
2. Pick **Asha Devi** and enter the PIN **`1111`**.
3. Tap the gold mic and talk to Bolti, or tap a suggested question on the Ask screen.

Demo data is fictional. If the data gets messy, use **Settings → Reset demo data**. The other demo sign-ins are Kavita Pawar (`2222`, Marathi) and the supervisor Dr. Meera Iyer (`9999`).

> Built for **Build with Gemini – Shape What's Next** (Customer & Frontline Voice Agents). This is a prototype: it records what a worker says and applies fixed danger-sign rules. It does not diagnose or advise.

## The problem

An ASHA worker writes each home visit by hand, often into more than one register, and a danger sign can sit on paper until the next check. Bolti Diary turns one spoken visit into every register entry it belongs to, and raises a same-day referral when a danger sign is present.

The app estimates the saving with a simple model: about 3 minutes to hand-write one register line against about 1 minute to speak a whole visit. This is an estimate, not a measurement. The assumption is printed under the number and can be changed with `BOLTI_MIN_PER_ENTRY` and `BOLTI_SPOKEN_MIN`.

## How it works

1. **Speak.** The worker says the visit in her own language: *"Sunita, seven months pregnant, BP 140 by 95, swelling in her feet, gave iron tablets."*
2. **Confirm.** Bolti shows a card with the fields it understood. Missing items are flagged, and every line can be changed by voice or tap.
3. **Save on tap.** Nothing is written until the worker taps Save.
4. **Registers and alerts update.** One confirmed visit writes to every register it belongs to. If a danger sign is present, a same-day PHC referral appears, with WhatsApp messages ready for the family and the supervisor.

## Screenshots

<table>
  <tr>
    <td align="center" width="25%"><img src="docs/screenshots/home.jpg" alt="Home" width="100%"><br><b>Home</b><br>Today's counts, time saved, spoken briefing, urgent cases</td>
    <td align="center" width="25%"><img src="docs/screenshots/bolti.jpg" alt="Bolti voice conversation" width="100%"><br><b>Bolti</b><br>Talk to the register in Hindi</td>
    <td align="center" width="25%"><img src="docs/screenshots/bolti-edit.jpg" alt="Boliye edit by voice" width="100%"><br><b>Boliye</b><br>Add a woman or change an address by voice</td>
    <td align="center" width="25%"><img src="docs/screenshots/ask.jpg" alt="Ask screen with an answer" width="100%"><br><b>Ask</b><br>Answers from her own records</td>
  </tr>
  <tr>
    <td align="center" width="25%"><img src="docs/screenshots/ask-live.jpg" alt="Ask by live voice" width="100%"><br><b>Ask, live voice</b><br>Ask out loud and hear the answer</td>
    <td align="center" width="25%"><img src="docs/screenshots/referrals.jpg" alt="Referrals" width="100%"><br><b>Referrals</b><br>WhatsApp, call, contacted, reached PHC</td>
    <td align="center" width="25%"><img src="docs/screenshots/registers.jpg" alt="Registers" width="100%"><br><b>Registers</b><br>Home visits, ANC, medicine, child growth, high risk, HMIS</td>
    <td align="center" width="25%"><img src="docs/screenshots/profile.jpg" alt="Profile" width="100%"><br><b>Profile</b><br>BP trend, danger sign, visit history</td>
  </tr>
  <tr>
    <td align="center" width="25%"><img src="docs/screenshots/mcp-card.jpg" alt="Mother-Child card" width="100%"><br><b>Mother-Child card</b><br>Printable digital copy</td>
    <td align="center" width="25%"><img src="docs/screenshots/gaps.jpg" alt="Care gaps" width="100%"><br><b>Care gaps</b><br>Rising BP and missed checks</td>
    <td align="center" width="25%"><img src="docs/screenshots/login.jpg" alt="Sign in" width="100%"><br><b>Sign in</b><br>Worker or supervisor, 4-digit PIN</td>
    <td></td>
  </tr>
</table>

## Features

| Screen | What it does |
|---|---|
| **Bolti** (Speak) | Talk to Bolti with Gemini Live. Record a visit, or change records by voice (Boliye): add a woman or child, change a name or address, remove a visit. Every action shows a card first, and only a tap writes. Removing a visit needs a tap and a reason, and voice alone never removes data. |
| **Ask** | Questions answered from the worker's own records, by tap or live voice: who is pregnant, who is due today, what was Sunita's last BP, how many iron tablets were given. The agent uses read-only tools, so answers come from stored visits and not from the model's memory. |
| **Home** | Visits today, people due, open referrals, the minutes saved, and a spoken morning briefing. Urgent PHC referrals come first with the reason. Care gaps show rising BP over three visits, missed ANC checks, and iron tablets against the target. |
| **Referrals** | One card per case with the danger sign in plain words and her latest BP, Hb and weight. A ready WhatsApp message goes to the family or the supervisor, there is a call button, and the case moves through contacted and reached PHC. |
| **Registers** | Home visits, Pregnant women (ANC), Medicine given, Child growth, and High risk and referral, each exportable as CSV or printable. A monthly **HMIS summary** and a printable **Mother and Child Protection (MCP) card** are included. Item numbering varies by state, so confirm the HMIS mapping with the district officer. |
| **Supervisor** | A live queue of flagged cases across workers, one row per woman, with Open, Contacted, Reached PHC and Closed. Only a supervisor can close a referral, and workers see only their own beneficiaries. |

Also in the prototype:

- **Danger signs follow fixed rules, never the AI.** Thresholds include BP at or above 140/90, severe headache, blurred vision, bleeding, fits, Hb below 7 g/dL and MUAC below 11.5 cm. The same file, `shared/danger_rules.json`, runs on the phone and on the server, and the server re-checks every visit.
- **Works offline.** The app shell is cached and visits and changes queue on the phone. Each change has a client ID, so a retry never duplicates it. An edit carries the value the phone last saw: a stale edit is refused, nothing is applied, and the worker chooses *keep mine*, *use theirs*, *save as new*, *retry* or *discard*.
- **Five languages.** English, हिंदी and मराठी are complete. বাংলা and తెలుగు are **beta**: alerts, danger-sign words and the main screens are translated, the rest shows English, and a native speaker should review the wording before field use.
- **Children and newborns.** A UIP vaccination card per child (22 doses, due and overdue dates, mark given or undo), birth weight rules, weight-loss and slow-growth flags, and newborn danger signs (jaundice, cold baby, cord infection, chest in-drawing).
- **Delivery and after.** Record a delivery (live birth, stillbirth, miscarriage): the baby gets her own record, and the mother gets home visits on days 3, 7, 14, 21, 28 and 42. Danger signs found at delivery raise a referral like any other visit.
- **Photo import.** Photograph a page of a paper register: Gemini reads the rows into drafts. Nothing saves until the worker checks each row and taps Save. The photo is not stored.
- **Alerts that leave the app.** A referral can be sent to the supervisor, and to the family if consent is recorded, by WhatsApp or SMS through Twilio. Every attempt is logged. Off by default.
- **Supervisor overview.** Villages ranked by what needs attention, a weekly digest written from the records (copy or send by WhatsApp), and an audit log.
- **Privacy.** Hashed PINs with lockout, expiring sign-in tokens, a forced PIN change outside demo mode, per-person consent for family messages, a JSON export of one person's records, and permanent erase on request. The audit log keeps ids and counts, never the name of an erased person.
- **Weak-network dictation.** With no network, the phone's own speech recogniser is used if it has an offline pack for the language. If not, the worker types the note, and the on-phone extractor and rules still run.
- **Voice-only mode.** The Speak screen shows just the mic, and "Type instead" brings back a text box.
- **Phone-call mode.** For basic phones: call, enter a PIN, speak the visit and press 1 to save. It runs in an in-app simulator (`/api/ivr/sim`); `/api/ivr/twilio` is a provider webhook, but no phone number is connected yet.

## Architecture

```mermaid
flowchart LR
  subgraph Phone["Worker's phone (PWA)"]
    UI["Home · Bolti · Ask · Registers"]
    Q["Offline queue (IndexedDB)"]
    R["On-phone danger rules"]
  end
  subgraph Run["Cloud Run · FastAPI"]
    API["REST API<br/>visits, changes, registers, alerts"]
    LIVE["Live relay (WebSocket)"]
    AG["Google ADK agents<br/>extract · ask · briefing"]
    DB[("SQLite registers")]
    RU["Danger rules<br/>re-checked on the server"]
  end
  subgraph G["Vertex AI"]
    GL["Gemini Live"]
    GM["Gemini"]
  end
  UI <--> API
  UI <--> LIVE
  Q --> API
  LIVE <--> GL
  API --> AG --> GM
  API --> DB
  API --> RU
```

| Part | What it does | Where |
|---|---|---|
| Live relay | Streams the worker's audio to Gemini Live and plays the reply, stopping when she talks over Bolti. Tools are scoped to the signed-in worker. | `backend/app/live.py` |
| Live tools | Read-only lookups for Ask, plus `propose_visit`, `propose_new_person`, `propose_change` and `propose_removal` for Bolti. A `propose_*` tool saves nothing; it returns a draft card, and only the worker's tap writes, through the normal endpoints. | `backend/app/live.py` |
| ADK agents | `bolti_understand` turns text into structured visit fields, `bolti_assistant` answers questions with record-lookup tools, and `bolti_briefing` writes the spoken briefing. | `backend/app/agent.py` |
| Registers | One transaction writes the visit to every register it belongs to. | `backend/app/store.py` |
| Danger rules | Fixed thresholds shared by server and phone. | `backend/app/rules.py`, `shared/danger_rules.json` |
| Fallback | If Vertex AI is not configured, extraction, alerts, briefings and record answers run on built-in rules, and the app says so in Settings. | `backend/app/fallback.py` |
| Web app | Vanilla ES modules, a service worker, and IndexedDB for the offline queue. | `web/` |

**Guardrails.** Nothing is saved without a tap. The agent does not diagnose or advise. Risk is decided by the rules, not the model. Access is restricted by role, and the server ignores any risk level the client sends.

## Run it locally

You need Python 3.12 or later. Vertex AI features also need a Google Cloud project with the Vertex AI API enabled.

```bash
python -m venv .venv
.venv/bin/pip install -r backend/requirements.txt pytest httpx

# Optional: turn on Gemini through Vertex AI (Application Default Credentials)
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=your-project-id
export GOOGLE_CLOUD_LOCATION=global
export GEMINI_MODEL=gemini-4-hydrogen
export GEMINI_LIVE_MODEL=gemini-3.8-live
export GEMINI_LIVE_LOCATION=us-central1

cd backend && ../.venv/bin/uvicorn app.main:app --port 8080
```

Open **http://localhost:8080** and sign in as Asha Devi with PIN `1111`. Use Chrome for the microphone. The app does not read `.env` by itself, so export the variables in your shell, or run `set -a; source .env; set +a` first. Without the Google variables the app still runs on built-in rules, and Settings shows that Gemini is off.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | empty | Google Cloud project used for Vertex AI |
| `GOOGLE_CLOUD_LOCATION` | `us-central1` | Region for the Gemini models (the hosted demo uses `global`) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model for extraction, questions and the briefing. Model availability depends on your project, and the hosted demo sets `gemini-4-hydrogen`. |
| `GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Gemini Live model for Bolti and Ask |
| `GEMINI_LIVE_LOCATION` | same as `GOOGLE_CLOUD_LOCATION` | Region for Gemini Live (the hosted demo uses `us-central1`) |
| `GEMINI_TTS_MODEL` | `gemini-3.8-flash-lite-tts` | Spoken read-back and briefing |
| `BOLTI_DEMO` | `true` | Shows demo PINs and allows "Reset demo data". Set `false` for a real deployment. |
| `BOLTI_DB` | `backend/data/bolti.db` | SQLite file path |
| `BOLTI_MIN_PER_ENTRY`, `BOLTI_SPOKEN_MIN` | `3`, `1` | Inputs to the time-saved estimate |
| `BOLTI_LIVE_TOOL_TIMEOUT` | `8` | Seconds allowed for each Live tool call |
| `BOLTI_TZ` | `Asia/Kolkata` | Time zone for "today" |
| `ALERT_WHATSAPP_NUMBER` | empty | Send every WhatsApp alert to one number, for demos |
| `BOLTI_NOTIFY_PROVIDER` | `off` | `off`, `log` (write messages to the log only) or `twilio` |
| `BOLTI_NOTIFY_CHANNELS` | `whatsapp` | Channels to use, comma separated (`whatsapp`, `sms`) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | empty | Twilio credentials for alert delivery |
| `TWILIO_WHATSAPP_FROM`, `TWILIO_SMS_FROM` | empty | Sender numbers, for example `whatsapp:+14155238886` |
| `BOLTI_PUBLIC_URL` | empty | Link added to supervisor messages |
| `BOLTI_GCS_BUCKET` | empty | Cloud Storage bucket for database snapshots. Empty turns snapshots off. |
| `BOLTI_GCS_OBJECT` | `bolti/bolti.db` | Object name for the snapshot |
| `BOLTI_SNAPSHOT_MINUTES` | `5` | How often the snapshot is written |
| `BOLTI_TOKEN_HOURS` | `12` | Sign-in lifetime |
| `BOLTI_MAX_PIN_FAILS`, `BOLTI_LOCK_MINUTES` | `5`, `5` | Wrong-PIN lockout |
| `BOLTI_PHONE_NUMBER`, `TWILIO_AUTH_TOKEN` | empty | Optional phone-call mode settings |

## Deploy to Cloud Run

The hosted demo runs on Cloud Run in `asia-south1` with its own service account.

```bash
gcloud iam service-accounts create bolti-run --project YOUR_PROJECT
gcloud projects add-iam-policy-binding YOUR_PROJECT \
  --member "serviceAccount:bolti-run@YOUR_PROJECT.iam.gserviceaccount.com" \
  --role roles/aiplatform.user

gcloud run deploy bolti-diary --source . --region asia-south1 --project YOUR_PROJECT \
  --service-account bolti-run@YOUR_PROJECT.iam.gserviceaccount.com --allow-unauthenticated \
  --set-env-vars GOOGLE_CLOUD_PROJECT=YOUR_PROJECT,GOOGLE_CLOUD_LOCATION=global,GEMINI_MODEL=gemini-4-hydrogen,GEMINI_LIVE_MODEL=gemini-3.8-live,GEMINI_LIVE_LOCATION=us-central1
```

The container listens on `$PORT`. SQLite on Cloud Run lives on the instance and is lost when it restarts. To keep the register, set `BOLTI_GCS_BUCKET` (give the service account `roles/storage.objectAdmin` on that bucket) and deploy with `--max-instances 1`: the database is restored from the latest snapshot at start and written back every few minutes, so a crash can lose up to that many minutes. Several instances sharing one register need a real database (see the roadmap). Before real use, set `BOLTI_DEMO=false`: demo PINs stop being shown and every worker must choose their own PIN at first sign-in.

## Tests

```bash
.venv/bin/python -m pytest tests -q      # API, roles, registers, alerts, offline sync, Live route and tools
node tests/local_extract.test.mjs        # on-phone extraction and rules in en/hi/mr
node tests/extras.test.mjs               # vaccination card, delivery, privacy and language text
python scripts/eval_extract.py -v        # accuracy on eval/visits.jsonl (add --backend gemini to score Gemini)
bash scripts/e2e_test.sh                 # sign-in, seed data, save-once and danger-rule checks on a fresh server
```

## Project layout

```
backend/app/   main.py (API) · live.py (Gemini Live relay and tools) · agent.py (ADK agents)
               store.py (registers) · rules.py (danger signs) · fallback.py (no-Gemini answers)
               reports.py (HMIS) · ivr.py (phone-call flow) · seed.py (demo data)
               childcare.py (vaccines, growth) · security.py (PINs, tokens) · notify.py (WhatsApp/SMS)
               overview.py (villages, digest) · snapshot.py (Cloud Storage backup)
shared/        danger_rules.json (one rule set for server and phone) · vaccine_schedule.json
web/           index.html · css/app.css · sw.js · manifest.webmanifest
               js/{app,extras,live,voice,api,i18n,rules,extract-local}.js
tests/         API, Live, offline changes and register-edit tests · local_extract.test.mjs
scripts/       e2e_test.sh · eval_extract.py · eval_local.mjs
eval/          visits.jsonl (labelled spoken notes)
docs/          hero.jpg · screenshots/
```

## Safety and scope

This is a prototype. It records information and applies fixed danger-sign rules for referral. It does not diagnose, prescribe or replace clinical judgement. A district clinical team must review the thresholds in `shared/danger_rules.json` before field use. All demo people are fictional. Do not enter real patient data in demo mode.

## Roadmap

- Pilot with one PHC and its ASHA workers, measuring documentation time and time to referral.
- A shared database (Firestore or Postgres) so several server instances can serve one register. Today: one instance plus Cloud Storage snapshots.
- A supervisor screen for removals and restores (the server already supports restore).
- A native-speaker review of the Bengali and Telugu wording, then more regional languages (Odia, Bhojpuri) once Gemini Live supports them.
- A held-out evaluation set recorded by real ASHA workers. The current set was written by the team and is small.
- The district immunisation officer should confirm `shared/vaccine_schedule.json` against the state schedule.
- A phone line for workers without smartphones, through the built call-flow module.
- ADK Agent Runtime with memory across visits.
- Test WhatsApp and SMS delivery against a real Twilio account and move it from demo to production.
