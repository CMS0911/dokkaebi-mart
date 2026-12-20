# Architecture — Dokkaebi Mart (도깨비 편의점)

## 1. Call path (Twilio Conversation Relay)

```
Caller ──PSTN──▶ Twilio Voice number
                   │  (Voice webhook → GET/POST /voice)
                   ▼
              TwiML:
              <Response>
                <Connect action="https://host/voice/after">
                  <ConversationRelay url="wss://host/ws"
                      language="ko-KR" ttsLanguage="ko-KR" transcriptionLanguage="multi"
                      ttsProvider="ElevenLabs" voice="UgBBYS2sOqTuMpoF3BR0-v4"
                      transcriptionProvider="Deepgram"
                      interruptible="any" welcomeGreetingInterruptible="any"
                      speechTimeout="1200"
                      welcomeGreeting="딸랑— 어서 오세요. …" hints="도깨비,편의점,우동,…">
                    <Language code="ko-KR" …/>
                    <Language code="en-US" …/>
                    <Parameter name="lang" value="ko"/>
                  </ConversationRelay>
                </Connect>
              </Response>
                   │
                   ▼  wss://host/ws  (X-Twilio-Signature verified)
        ┌───────────────────────────────────────────────────────────┐
        │ FastAPI  /ws  →  RelaySession                             │
        │   receive: setup · prompt · interrupt · dtmf · error      │
        │   send   : text(token,last) · language · end(handoffData) │
        └───────────────────────────────────────────────────────────┘
                   │
        prompt: {"voicePrompt", "lang", "last"}
                   │
        ┌──────────▼──────────┐   crisis signal?  ┌────────────────────────┐
        │ guardrail.check()   ├──── yes ─────────▶│ fixed reply: 109 ·     │
        │ (regex, ko + en)    │                   │ 1577-0199 · 129        │
        └──────────┬──────────┘                   │ → {"type":"end",       │
                   │ no                           │    handoffData: …}     │
                   ▼                              └────────────────────────┘
        ┌──────────────────────┐
        │ Brain: Gemini REST   │  functionCall ⇄ functionResponse loop
        │ (or FallbackBrain)   │
        └──────────┬───────────┘
                   │ tools
   shelf() · tab() · remember(...) · nightLog(...) · forget()
                   │
                   ▼
        SQLite: callers (tab) · calls · ledger · safety_events
```

After `{"type":"end"}` (or a hang-up) Twilio requests the `<Connect action>` URL `/voice/after` with
`HandoffData`; a `crisis-handoff` answer plays the helpline sentence once more and hangs up.

## 2. Conversation Relay message contract (what this repo implements)

Inbound (from Twilio):

| type | fields used | handling |
| --- | --- | --- |
| `setup` | `sessionId`, `callSid`, `from`, `customParameters.lang` | hash caller number, load tab, open a `calls` row, note `call_count` |
| `prompt` | `voicePrompt`, `lang`, `last` | ignore when `last=false`; detect language; guardrail; LLM turn |
| `interrupt` | `utteranceUntilInterrupt` | shorten the assistant turn in history so the model only assumes what was heard |
| `dtmf` / `info` / `error` | — | logged / ignored |

Outbound (to Twilio):

| type | fields | when |
| --- | --- | --- |
| `text` | `token`, `last` | streamed reply chunks (`\S+\s*` chunks keep spaces and punctuation) |
| `language` | `ttsLanguage` (`ko-KR` / `en-US`) | when the caller switches language |
| `end` | `handoffData` (JSON string) | after a crisis guardrail hit (`reasonCode: crisis-handoff`) |

## 3. Memory (SQLite, `app/memory.py`)

| table | columns | notes |
| --- | --- | --- |
| `callers` | `caller_hash` PK, `nickname`, `last_order`, `next_note`, `call_count`, `first_seen`, `last_seen` | the “tab”. `caller_hash = sha256(pepper + phone)[:16]` — the phone number is never stored |
| `calls` | `id`, `caller_hash`, `started_at`, `ended_at`, `lang`, `turns`, `outcome`, `summary` | `outcome`: `normal` / `crisis-handoff` |
| `ledger` | `id`, `created_at`, `line_ko`, `line_en` | anonymous receipt lines for `/ledger` |
| `safety_events` | `id`, `created_at`, `caller_hash`, `category` | counter only, no transcript |

**Write path for memory**

- During the call: the LLM calls `remember(nickname, last_order, next_note)` (merging non-empty fields).
- At `on_close`: if the LLM never called `remember`, `brain.summarize()` asks Gemini for a JSON
  `{nickname, last_order, next_note}` (given the *previous* memory so a real order is not erased).
- If no `nightLog` was called but the order changed this call, a template receipt line is added.
- `forget()` → `DELETE` caller row, calls, safety events.

## 4. Guardrail (`app/guardrail.py`)

- Runs on the caller's transcript **before** the LLM. ~35 regexes across Korean and English
  (self-harm and harm-to-others categories) with negation handling:
  `죽고 싶지 않아요`, `I don't want to die` do not trigger; hyperbole (`죽겠어요`, “tired to death”) is not matched.
- On a hit: fixed bilingual reply (109 · 1577-0199 · 129), `safety_events` counter +1, session ends with
  `{"type":"end","handoffData": …}`. No ledger line and no memory are written for that call.
- `/voice/after` repeats the numbers if the `HandoffData` contains `crisis-handoff`.

## 5. Tools & prompt (`app/tools.py`, `app/persona.py`)

- Gemini function declarations: `shelf`, `tab`, `remember`, `nightLog`, `forget` (schema in `TOOL_DECLARATIONS`).
- System prompt: persona, 1–3 spoken sentences, mirror the caller's language, “호칭/해요체”, no statistics in-call,
  the remember/nightLog rule, and the safety override text.
- Each turn the prompt gets: KST date/time, the caller's language, the caller's tab (formatted from SQLite),
  and an “interrupted after” note when the previous reply was cut off.
- `shelf()` is deterministic per KST date (`random.Random("dokkaebi-" + date)`) — 4 of 12 comfort items + eggs + 덕담.

## 6. Web demo (`/demo`, `/api/demo/*`)

- `POST /api/demo/start {caller, lang}` → creates a `RelaySession` with `send=None` (same engine; the browser
  keeps a stable demo caller id in `localStorage` so “call again and it remembers” works).
- `POST /api/chat {session_id, message}` → `RelaySession.process_user_text` → `{reply, lang, guardrail, ended, tool_events}`.
- `POST /api/demo/end {session_id}` → `on_close()` (memory summarise) → returns the saved tab.
- The page uses Web Speech API (`speechSynthesis` + `webkitSpeechRecognition`) when available; the text box always works.

## 7. Deployment

- Single process: FastAPI + uvicorn serves HTTP and the WebSocket on the same port.
- `render.yaml` (Render Blueprint) and `Procfile` are included; any host that supports Python 3.12 and
  WebSockets works (Railway, Fly.io, a VPS).
- **Twilio signature validation** is on by default (`REQUIRE_SIGNATURE=true` + `TWILIO_AUTH_TOKEN`);
  the WebSocket handshake is validated against the `WS_URL` that was handed to Twilio in the TwiML
  (`settings.effective_ws_url()`). Set `REQUIRE_SIGNATURE=false` only for local smoke tests.
- SQLite lives at `DATABASE_PATH` (`data/dokkaebi.sqlite3` by default). On ephemeral filesystems (e.g. free
  hosting tiers) the file resets on redeploy; the demo number only needs it for the length of a judging period.
