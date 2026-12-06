<div align="center">

# Bolti Diary · बोलती डायरी

## On the sign-in screen, **select ASHA (Asha Devi)** and type the password (PIN) **`1111`**.

**Speak one sentence. Every register fills itself.**
A voice-first register for ASHA and Anganwadi workers.

### 🌐 Live demo: **https://bolti-diary-572928953208.asia-south1.run.app**

Hosted on Google Cloud Run (asia-south1). Sign in as **Asha Devi**, PIN **`1111`**. Demo data is fictional; use Settings → Reset demo data to start fresh.

[![Gemini Live](https://img.shields.io/badge/Gemini%20Live-API%20integration-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)](https://ai.google.dev/gemini-api/docs/live)

![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google%20ADK-4285F4?logo=google&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-8E75B2?logo=googlegemini&logoColor=white)
![PWA](https://img.shields.io/badge/PWA-offline--ready-5A0FC8)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Languages](https://img.shields.io/badge/English%20%C2%B7%20%E0%A4%B9%E0%A4%BF%E0%A4%82%E0%A4%A6%E0%A5%80%20%C2%B7%20%E0%A4%AE%E0%A4%B0%E0%A4%BE%E0%A4%A0%E0%A5%80-ff9933)

<img src="docs/hero.jpg" alt="Bolti Diary: speak a home visit, read back, four registers filled" width="100%">

</div>

## 👋 Quick start (2 minutes)

1. **Try the hosted app:** open https://bolti-diary-572928953208.asia-south1.run.app (no install). Or run it locally with Docker: `docker compose up --build`, then open **http://localhost:8080**.
2. On the sign-in screen, **select ASHA (Asha Devi)** and type the password (PIN) **`1111`**.
3. Tap the mic and speak a home visit in Hindi, English or Marathi, or just type it.

> Use Chrome for the microphone. Demo data resets on restart. All demo people are fictional.

## See it in action

<img src="docs/more.jpg" alt="BP trend, referrals, Poochiye, registers, HMIS summary, MCP card" width="100%">

**A voice-first register for ASHA and Anganwadi workers.** After a home visit, the worker speaks one sentence in her own language:

> “Sunita, seven months pregnant, BP 140 by 95, swelling in her feet, gave iron tablets.”

Bolti Diary picks out each detail, reads the numbers back for confirmation, fills every register at once and flags danger signs (“Send Sunita to the PHC today”). Each morning it gives a spoken briefing.

Built for the **Gemini Live** hackathon, Healthcare theme: the voice flow is being moved onto the Gemini Live API for natural, real-time conversation in Hindi, Marathi and English.

## Run it

```bash
docker compose up --build
```

Open **http://localhost:8080** and sign in with a demo profile. The demo PINs are shown on screen: Asha Devi `1111`, Kavita Pawar `2222`, supervisor Dr. Meera Iyer `9999`.

No API keys are needed. Without a key, extraction, danger alerts, briefings and record questions run on built-in rules. To turn on Gemini, copy `.env.example` to `.env`, set `GEMINI_API_KEY` (from [Google AI Studio](https://aistudio.google.com/apikey)) and run the command again.

> Use Chrome or Edge for live browser speech recognition. In other browsers, recording falls back to Gemini transcription (needs a key) or typing.

## Features

| # | Feature | What it does |
|---|---|---|
| 1 | **Voice entry** | Tap the mic and speak. Live transcript, auto-stop on silence, audio-level ring. English, Hindi, Marathi and Hinglish. |
| 2 | **Smart extraction** | An ADK agent on Gemini turns speech into fields: name, months, BP, weight, Hb, MUAC, symptoms (with negation: “no swelling”), medicines with quantities. Spoken numbers work (“एक सौ चालीस बटा पचानवे” → 140/95). It asks for missing items (“What was her BP?”). Offline, on-phone rules do the same job. |
| 3 | **Read-back** | Reads the values back in the worker's language, highlighting each line. She says **“haan / हो / yes”** to save, or speaks a correction (“BP 130 by 85”). Every line can also be fixed by tapping. |
| 4 | **Register auto-fill** | One confirmed visit writes to every register it belongs to: Home visits, Pregnant women (ANC), Medicine given, Child growth, High risk & referral. Export to CSV or print. |
| 5 | **Danger alerts** | Fixed thresholds from the MCP card danger signs (BP ≥ 140/90, bleeding, fits, blurred vision, severe headache, Hb < 7, MUAC < 11.5 cm…). They raise a same-day PHC referral, with one-tap calls to 108 and the supervisor. |
| 6 | **Morning briefing** | A spoken summary: urgent referrals first, then visits due today (ANC schedule: monthly, every 2 weeks in month 7, weekly from month 8). |
| 7 | **Voice questions** | “Who needs follow-up today? Only names.” “What was Sunita's last BP?” The agent answers from her records only, using tools, and speaks the answer. |
| 8a | **WhatsApp alerts** | On a referral, one tap opens WhatsApp with a ready message: to the family (what was found, go to the PHC today, call 108, bring the MCP card) in the worker's language, and to the supervisor (patient, danger signs, link to the case). Sent from the worker's own WhatsApp: no SIM, API or cost. |
| 8b | **Memory across visits** | BP trend alert (“BP rising at 3 visits in a row: 118 → 128 → 136”) flags a watch before the 140 line is crossed. Care gaps per mother: missed ANC check-ups (4 by month 9), iron tablets against the 180 target, BP not taken. Shown on Home, the profile, the briefing and to the Ask agent. |
| 9 | **Time saved today** | Home and the saved screen show the minutes of register writing avoided (≈3 min per handwritten line vs ≈1 min to speak a visit). The assumption is printed under the number and set with `BOLTI_MIN_PER_ENTRY` / `BOLTI_SPOKEN_MIN`. It is an estimate, not a measurement. |
| 10 | **Voice-only mode** | On by default: the Speak screen shows only the mic. “Type instead” (or Settings) brings the text box back; it also appears automatically if the phone has no speech input. |
| 11 | **Phone-call mode** | For basic phones with no data: call a number, enter the PIN, speak the visit, hear the read-back, press 1 or say “haan” to save. `backend/app/ivr.py` is a provider-neutral call flow; `/api/ivr/twilio` is a Twilio webhook and `/api/ivr/sim` powers the in-app simulator (Home → “No smartphone?”). |
| 12 | **Official formats** | Registers → *HMIS (monthly)*: ANC, anaemia, hypertension, referral and MUAC counts for a month, CSV/print. Profile → *MCP card*: a printable digital copy of the Mother and Child Protection card. Item numbering varies by state, so confirm the mapping with the district HMIS officer. |
| 8 | **Supervisor view** | A live queue of flagged cases across workers: Open → Contacted → Reached PHC → Closed, with notes and history, plus insights: referrals stuck over 48 h, open danger cases by village, and per-worker ANC coverage, due/overdue visits and care gaps. |

Also included:
- **Works offline.** The app shell is cached. Visits queue in IndexedDB and sync when the phone reconnects, with no duplicates.
- **Role-based access.** Workers only see their own beneficiaries; only a supervisor can close a referral.
- **Fully translated.** The whole interface is in English, हिंदी and मराठी.

## How the agent works

Built with the **Google Agent Development Kit (ADK)** on **Gemini** (`gemini-3.5-flash-lite` by default, about 1 second per step).

```mermaid
flowchart LR
  A[1 Speak] --> B[2 Transcribe<br/>browser STT / Gemini]
  B --> C[3 Understand<br/>ADK agent + Gemini<br/>JSON schema]
  C --> D[4 Verify<br/>read-back, worker says yes]
  D -- correction --> C
  D -- yes --> E[5 Record<br/>all registers]
  E --> F[6 Protect<br/>fixed danger rules]
  F --> G[7 Alert<br/>same-day PHC referral]
  G --> H[8 Follow up<br/>supervisor queue + briefing]
```

| Agent step | What it does | Where |
|---|---|---|
| Understand | Transcript → structured fields; asks if something is missing | `bolti_understand` LlmAgent, `output_schema` (`backend/app/agent.py`) |
| Verify | Reads values back and waits for “yes” | Phone (`web/js/app.js`): nothing is saved without confirmation |
| Record | Writes the confirmed visit to every register in one transaction | `store.save_visit` |
| Protect | Checks danger signs; never decided by the model | `rules.py` + `shared/danger_rules.json` (same file runs on the phone) |
| Remember | Answers questions and builds briefings from past visits | `bolti_assistant` LlmAgent with tools, one ADK session per worker per day |

**Guardrails.** Nothing is saved without confirmation. The agent does not diagnose or advise. The server re-checks risk and ignores what the client sends. Access is restricted by role.

## Architecture

```
Phone (PWA)                         Server (FastAPI, Docker / Cloud Run)
├─ Mic → Web Speech API ──┐         ├─ /api/extract   → ADK agent (Gemini)
│        or MediaRecorder ┼────────►├─ /api/transcribe→ Gemini audio
├─ Confirm + read-back    │         ├─ /api/tts       → Gemini TTS (hi/mr voices)
│   (speechSynthesis)     │         ├─ /api/visits    → registers + rules → alerts
├─ On-phone rules + extraction      ├─ /api/briefing, /api/ask → ADK agent + tools
└─ IndexedDB offline queue          └─ SQLite register database (volume /data)
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Turns on Gemini features. Optional. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Extraction, questions, briefing, transcription |
| `GEMINI_TTS_MODEL` | `gemini-3.8-flash-lite-tts` | Spoken read-back where the phone has no Hindi/Marathi voice |
| `BOLTI_DEMO` | `true` | Shows demo PINs and allows “Reset demo data” |
| `BOLTI_PHONE_NUMBER` | empty | The number shown on the phone-mode screen once a Twilio number points its voice webhook at `/api/ivr/twilio` |
| `TWILIO_AUTH_TOKEN` | empty | If set, Twilio webhook signatures are verified |
| `ALERT_WHATSAPP_NUMBER` | empty | Routes every WhatsApp alert to one number for demos (demo data uses +91 90273 32533) |

## Deploy to Cloud Run

[![Run on Google Cloud](https://deploy.cloud.run/button.svg)](https://deploy.cloud.run/?git_repo=https://github.com/utkarsh3651-lgtm/Bolti-Diary-Live)

Or from a terminal:

```bash
gcloud run deploy bolti-diary --source . --region asia-south1 --allow-unauthenticated \
  --set-env-vars GEMINI_API_KEY=YOUR_KEY
```

The container listens on `$PORT`. SQLite on Cloud Run is per instance and is lost when the instance restarts, so it suits a demo. For a pilot, use `--max-instances 1` with a mounted volume, or move the store to Firestore (see Roadmap).

## Tests

```bash
pip install -r backend/requirements.txt pytest httpx
python -m pytest tests -q            # API, roles, registers, alerts, idempotent sync, fallbacks
node tests/local_extract.test.mjs    # offline extraction + rules in en/hi/mr
```

## Project layout

```
backend/app/   main.py (API) · agent.py (ADK agents, Gemini speech) · store.py (registers)
               rules.py (danger signs) · fallback.py (no-key briefing/answers) · seed.py (demo data)
shared/        danger_rules.json (one rule set for server and phone)
web/           index.html · css/app.css · js/{app,voice,api,i18n,rules,extract-local}.js · sw.js
tests/         test_api.py · local_extract.test.mjs
```

## Safety and scope

This is a prototype. It records information and applies fixed danger-sign rules for referral. It does not diagnose, prescribe or replace clinical judgement. The thresholds in `shared/danger_rules.json` must be reviewed by the district clinical team before field use. All demo people are fictional; do not enter real patient data in demo mode.

## Roadmap

- Firestore store and ADK Agent Runtime deployment with Memory Bank (the code keeps the store and agent behind small interfaces for this)
- More languages (Bhojpuri, Bengali, Odia, Telugu…) and an IVR line for workers without smartphones
- Export in the exact formats of state HMIS / Poshan Tracker registers
- 3-month pilot: 50 workers with Bolti Diary vs 50 without, measuring documentation time, completeness and time to referral
