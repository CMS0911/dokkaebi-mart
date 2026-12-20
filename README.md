# 새벽 세 시, 도깨비 편의점 — Dokkaebi Mart

> **“A convenience store that only opens at 3 a.m. — and the shopkeeper remembers you.”**
>
> Twilio Voice AI Hackathon 2027 · **Track 2 — The Voice-First NPC** · solo entry by Minseo Choi (최민서)

Dokkaebi Mart is a real-time **voice-first NPC** built on **Twilio Conversation Relay**.
Call the number and a 300-year-old **dokkaebi** (Korean goblin) night-shift clerk answers. The caller
doesn't order snacks — they order *comfort*: a late-night worry and a “comfort order” (e.g. warm udon,
two eggs on the house, one gentle word with no nagging). The dokkaebi writes it on a receipt, saves a
three-line memory, and the next time you call — *“Oh, it's you. The udon with two eggs, right?”*

- **Live call (after Twilio number is bound):** see `docs/TWILIO_SETUP.md`
- **Browser demo (same conversation engine, Web Speech API):** `GET /demo`
- **Public 「새벽 장부」 Midnight Ledger (anonymous receipts):** `GET /ledger`
- **Health:** `GET /healthz`

---

## What happens on a call

1. **딸랑—** Twilio plays the welcome greeting: “어서 오세요. 새벽 세 시에만 문을 여는 도깨비 편의점이에요. 오늘은 뭐 때문에 잠이 안 오세요?”
2. The caller talks. Twilio Conversation Relay does STT → sends `prompt` messages over a WebSocket →
   our server replies with streamed `text` tokens that Twilio turns into speech (ElevenLabs **v4** voice).
3. The dokkaebi **calls tools** while talking:

   | Tool | What it does |
   | --- | --- |
   | `shelf()` | Tonight's shelf (deterministic per KST date — warm udon, sikhye, ginger tea … plus “eggs on the house” and “one gentle word, no nagging”) |
   | `tab()` | This caller's tab: nickname, last order, the note from last time (SQLite, keyed by a peppered hash of the caller number) |
   | `remember(nickname, last_order, next_note)` | Save the three-line memory for next time |
   | `nightLog(line)` | Write one **anonymous** receipt line to the public Midnight Ledger (phone numbers / e-mails are stripped) |
   | `forget()` | “잊어 줘” — erase this caller's tab |

4. Interruptions and corrections are first class: Twilio sends `interrupt` messages, and the model is
   told only what the caller actually heard (`utteranceUntilInterrupt`) so it never repeats itself.
5. When the call ends, a short 3-line memory summary is stored (if the model didn't already call `remember`)
   and one receipt line is added to the ledger if the order changed.
6. **Multilingual:** Conversation Relay runs with `transcriptionLanguage="multi"` (Deepgram auto language
   detection, with ElevenLabs TTS). When the caller switches between Korean and English, the server sends a
   `{"type":"language","ttsLanguage":…}` message and the dokkaebi answers in the caller's language.

## Safety guardrail (highest priority)

Dokkaebi Mart is **not** counselling, therapy or a crisis line.

- The caller's transcript is checked **before** the LLM sees it (`app/guardrail.py`). On a crisis signal
  (suicide, self-harm, harm to others) the shopkeeper **steps out of character** and shares the Korean
  public helplines — **109** (자살예방상담전화) · **1577-0199** (정신건강 위기상담전화) · **129** (복지 위기 알림) —
  then ends the Conversation Relay session with a `crisis-handoff` handoff, and the `<Connect action>` handler
  repeats the numbers before hanging up.
- Ordinary late-night hyperbole (“오늘 일 때문에 죽겠어요”) does **not** trigger it, and negations
  (“죽고 싶지 않아요”, “I don't want to die”) are not treated as crisis signals.
- The website and demo carry the fixed line: **“도깨비 편의점은 전문 상담·치료를 대신하지 않습니다.”**
- No transcript is stored. Only: a peppered caller hash, the 3-line tab, anonymous ledger lines, and a counter
  of guardrail hits.

## Why this call exists — the 3 a.m. numbers (official statistics, Korea)

| Statistic | Source |
| --- | --- |
| **8.244M single-person households — 36.6 %** of all households (Seoul 40.5 %) | 국가데이터처, 「2026 통계로 보는 1인가구」 (2026-12) |
| **48.9 %** of single-person households say they feel lonely (vs 38.2 % overall) | 국가데이터처, 「2025년 사회조사」 |
| **61.4 %** of Seoul's loneliness hotline ‘외로움안녕120’ calls arrive at night; **81 %** wanted “someone to talk to” | 서울특별시 (2026-03) |
| **47.3 %** answer rate of the suicide-prevention line 109 (352,914 calls in 2025) | 보건복지부 자료 (2026-09) |
| **797,862** insomnia patients (2025); Songpa-gu, Seoul ranks 3rd nationwide | 건강보험심사평가원 (2026-08) |

Single-person households ≠ loneliness; these numbers show the *gap* — a non-crisis late-night conversation —
not a claim to treat anyone. Dokkaebi Mart targets the gap between “I can't sleep” and “I need a counsellor”.

## Architecture

```
Caller ──PSTN──▶ Twilio Voice ──TwiML: <Connect><ConversationRelay url="wss://…/ws">
                                   │  STT (Deepgram, multi-language) · TTS (ElevenLabs v4) · interruptions
                                   ▼
                        FastAPI app (this repo)
                         ├─ /voice        → TwiML (<ConversationRelay>, <Language ko-KR / en-US>, <Parameter>)
                         ├─ /ws           → Conversation Relay WebSocket (setup / prompt / interrupt)
                         │                 └─ RelaySession ── guardrail → LLM (Gemini, function calling)
                         │                                   └─ tools: shelf · tab · remember · nightLog · forget
                         ├─ /voice/after  → <Connect action> (crisis handoff says 109·1577-0199·129)
                         ├─ /api/demo/*   → browser demo (same RelaySession, Web Speech API)
                         ├─ /ledger       → public Midnight Ledger (anonymous receipts)
                         └─ SQLite        → callers (tab) · calls · ledger · safety_events
```

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Project structure

```
app/
  main.py        FastAPI app: /voice, /voice/after, /ws, /api/demo/*, /api/chat, /api/ledger, pages
  relay.py       RelaySession — Conversation Relay protocol, tool loop, interrupt & memory wrap-up
  llm.py         Gemini REST brain (function calling) + deterministic FallbackBrain (no key)
  guardrail.py   crisis-signal detection + fixed helpline replies + handoff payload
  persona.py     system prompt, greetings, fixed lines
  tools.py       shelf bank, tab/remember/nightLog/forget, Gemini function declarations
  memory.py      SQLite store (hashed caller, tab, calls, ledger, safety events)
  twiml.py       TwiML builders + X-Twilio-Signature validation
  config.py      env-driven settings
  static/        index.html · demo.html · ledger.html
scripts/
  try_llm.py     live end-to-end script with real Gemini (two calls from the same number)
  smoke_ws.py    WebSocket smoke test against a local server (setup/prompt/interrupt/guardrail)
tests/           30 pytest tests (guardrail, memory, tools, relay, API, WebSocket, signatures)
docs/            ARCHITECTURE · DEMO_SCRIPT · TWILIO_SETUP · TEST_LOG
```

## Run locally

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

# 1) offline — no API key needed (rule-based FallbackBrain)
BRAIN=fallback REQUIRE_SIGNATURE=false uvicorn app.main:app --reload --port 8000
# open http://localhost:8000/demo  (Chrome recommended for Web Speech API)

# 2) live LLM (Google Gemini)
export GEMINI_API_KEY=...          # default model: gemini-3.5-flash-lite
uvicorn app.main:app --port 8000
```

Environment variables are listed in [`.env.example`](.env.example):

| Variable | Default | Purpose |
| --- | --- | --- |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Public https URL; the WebSocket URL is derived (`wss://…/ws`) |
| `WS_URL` | — | Explicit `wss://` URL for Conversation Relay (overrides the derived one) |
| `GEMINI_API_KEY` | — | Google AI Studio key (REST `generateContent`) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model (Gemini 2.5 models are retired for new API keys) |
| `BRAIN` | `auto` | `auto` / `gemini` / `fallback` |
| `TWILIO_AUTH_TOKEN` | — | Enables `X-Twilio-Signature` validation on `/voice` and `/ws` |
| `REQUIRE_SIGNATURE` | `true` | Turn off only for local testing |
| `ALLOWED_CALLERS` | — | Optional comma-separated allow-list of caller numbers |
| `TWILIO_TTS_PROVIDER` / `TWILIO_VOICE` | `ElevenLabs` / `UgBBYS2sOqTuMpoF3BR0-v4` | Voice settings for `<ConversationRelay>` |
| `TWILIO_TRANSCRIPTION_PROVIDER` | `Deepgram` | Required for `transcriptionLanguage="multi"` |
| `TWILIO_SPEECH_TIMEOUT` | `1200` | ms of silence before Twilio sends the final prompt |
| `DATABASE_PATH` | `data/dokkaebi.sqlite3` | SQLite file |
| `CALLER_HASH_PEPPER` | dev value | Pepper for SHA-256 of caller numbers — **change in production** |

## Tests

```bash
python3 -m pytest -q          # 30 passed
# WebSocket smoke test (local server, fallback brain):
REQUIRE_SIGNATURE=false BRAIN=fallback uvicorn app.main:app --port 8123 &
python3 scripts/smoke_ws.py ws://127.0.0.1:8123/ws
# Live Gemini run (needs GEMINI_API_KEY):
python3 scripts/try_llm.py
```

See [`docs/TEST_LOG.md`](docs/TEST_LOG.md) for the recorded results.

## Twilio setup (summary)

1. Twilio Console → Voice → Settings → Privacy & Security → accept the **Predictive and Generative AI/ML
   Features Addendum**.
2. Deploy this app somewhere public over HTTPS (Render / Railway / Fly.io / a small VPS; `render.yaml` included).
   Set env vars (`PUBLIC_BASE_URL`, `GEMINI_API_KEY`, `TWILIO_AUTH_TOKEN`, `CALLER_HASH_PEPPER`).
3. Buy a US local number (first month free on an upgraded account), then set the number's Voice webhook
   (`A call comes in`) to `https://<host>/voice` or attach a TwiML App whose Voice URL is `/voice`.
4. Redeem the hackathon $25 promo code in Billing → Overview → Add more funds → **Redeem promo code**,
   upgrade, and **turn auto-recharge off**.
5. Call the number. Optional: set `ALLOWED_CALLERS` to keep the demo number closed until judging.

Step-by-step details: [`docs/TWILIO_SETUP.md`](docs/TWILIO_SETUP.md).

## Privacy & ethics

- Phone numbers are never stored — only `SHA-256(pepper + number)[:16]`.
- Call transcripts are not persisted; the tab keeps at most a nickname, an order and one short note.
- “잊어 줘” (or saying *forget me*) deletes the caller's tab and call rows.
- The public ledger contains anonymous one-line receipts only; a sanitiser strips phone-like numbers and e-mails.
- Crisis signals stop the character before the LLM runs and route to public helplines (109 · 1577-0199 · 129).
- **AI disclosure:** the code, prompt, and tests were written with AI assistance (Claude / ChatGPT-class
  coding assistants); the concept, conversation direction, Korean copy and design decisions are the author's.
  Live replies come from Google Gemini; voice from ElevenLabs v4 via Twilio Conversation Relay.

## License

[MIT](LICENSE) © 2026 Minseo Choi
