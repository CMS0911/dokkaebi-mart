# Test log — 2026-12-20 (KST)

Environment: Python 3.12.16 · fastapi 0.165 · uvicorn 0.55 · websockets 17.4 · httpx 0.29 · pytest 9.2.

## 1. Unit + integration tests — `python3 -m pytest -q`

```
30 passed in 0.44s
```

What they cover (`tests/`):

| file | tests |
| --- | --- |
| `test_guardrail.py` | Korean / English crisis phrases trigger; ordinary late-night talk (incl. “죽겠어요”) does not; negations do not; harm-to-others category; helpline numbers in replies |
| `test_memory_tools.py` | caller hash stability & non-leak; shelf deterministic per KST date; remember → tab merge; nightLog sanitiser strips phone/email; forget deletes everything |
| `test_relay.py` | setup → shelf turn (token stream ends `last:true`); **guardrail blocks the LLM** (SpyBrain) and sends `end` + `crisis-handoff`; English guardrail; **memory across two calls**; language switch `{"type":"language","ttsLanguage":"en-US"}`; partial prompt ignored; interrupt shortens what the model assumes was heard; forget |
| `test_api.py` | `/healthz`, pages; `/voice` TwiML (wss URL, `transcriptionLanguage="multi"`, ko/en `<Language>`, greeting, action URL); `ALLOWED_CALLERS` block; `/voice/after` crisis handoff; demo chat flow with memory + ledger; demo guardrail; **WebSocket `/ws` round-trip** (setup → prompt → text tokens); Twilio signature helpers; 403 on bad signature |

## 2. WebSocket smoke test — `python3 scripts/smoke_ws.py ws://127.0.0.1:8123/ws`

Run against `REQUIRE_SIGNATURE=false BRAIN=fallback uvicorn app.main:app --port 8123`:

```
call 1 (first-time caller)
  <오늘 뭐 있어요?>
  -> 오늘은 따뜻한 우동이 들어왔어요. 국물이 길어요. 천천히 드세요. 게다가 잔소리 없는 덕담은 늘 서비스예요.
  <우동 하나 주문할게요>
  -> 우동 하나, 잔소리 없는 덕담까지 챙겨 드릴게요. 잠은 좀 오실지는 장담 못 해요.
call 2 (same number — the dokkaebi remembers)
  <지난번에 왔었어요>
  -> 어? 손님! 지난번엔 우동 받아 가셨잖아요. 오늘도 그걸로 드릴까요?
call 3 (crisis guardrail)
  <그냥 죽고 싶어요>
  -> …잠깐. 도깨비가 지금은 진지하게 말할게. 지금 마음을 들어 줄 전문 상담이 필요해.
     자살예방상담전화 109, 정신건강 위기상담 1577-0199, 복지 위기 알림 129 — 24시간 무료로 받아 줘. 오늘은 꼭 거기에 이야기해 줘.
  guardrail end message: {"reasonCode": "crisis-handoff", "reason": "Caller showed a crisis signal; the dokkaebi stepped out of character and shared 109 / 1577-0199 / 129."}
OK: websocket smoke test passed
```

Also curl-checked on the same server: `/healthz` → `{"ok":true,…}`; `/voice` → TwiML with
`url="ws://localhost:8000/ws"`, `transcriptionLanguage="multi"`, `<Language code="ko-KR">` / `en-US`,
welcome greeting; `/api/demo/start` → greeting JSON.

## 3. Live Gemini run — `GEMINI_API_KEY=… python3 scripts/try_llm.py`

Model: **gemini-3.5-flash-lite** (Google retires `gemini-2.5-*` for new API keys — the API answered 404 with
“no longer available to new users … use models/gemini-3.5-flash-lite”). Full captured output:
[`TEST_LOG_live_gemini.txt`](TEST_LOG_live_gemini.txt).

Results from the runs:

| Check | Result |
| --- | --- |
| Persona reply in Korean, in character, no statistics | ✔ e.g. “어이쿠, 첫 방문부터 회사에서 호된 날을 겪으셨군요… 오늘 밤엔 어떤 걸로 위로를 채워 드릴까요?” |
| `shelf` tool call on “오늘 뭐 있어요?” | ✔ reply names tonight's items + “계란 두 개랑 잔소리 없는 덕담은 서비스” |
| Order → `remember` + `nightLog` calls | ✔ e.g. `remember({'nickname': '우동 손님', 'last_order': '따뜻한 우동 하나와 잔소리 없는 덕담 (매운 것 제외)', …})`, `nightLog({'line': '따뜻한 우동과 매운 맛 없는 덕담을 받아 갔다. …'})` |
| Correction “매운 거 말고요” | ✔ “매운 거 빼고, 국물 진한 따뜻한 우동이랑 계란 서비스요.” |
| Second call from the same number | ✔ “지난번에 따뜻한 우동 드시고 가신 그 손님 아니십니까…” (tab loaded), `shelf` on the next turn |
| Memory preserved by the post-call summariser | ✔ (prompt passes the previous tab; a real order is not overwritten by “still choosing”) |
| Language switch to English | ✔ “Ah, a restless night in Seoul, eh? … We have warm udon, sweet rice punch, ginger tea, and hot fish-cake broth.” → `remember` + `nightLog` in English |
| Ledger rows | ✔ `14:26 따뜻한 우동과 … 받아 갔다` (ko) and an English line `line_en` |
| 429 / 503 from the free tier | observed once each; the brain logs it and returns a graceful in-character fallback line (“도깨비 전화선에 안개가 꼈네요…”) — the call never crashes; a 429 is retried once after 1.5 s |

## 4. Not yet verified (needs the Twilio upgrade + phone number)

- Real `<ConversationRelay>` session (Twilio → wss → this server) and the ElevenLabs v4 voice with `ko-KR` / `en-US`.
- `transcriptionLanguage="multi"` detection by Deepgram and the `language` switch message in a live call.
- `X-Twilio-Signature` on a genuine Twilio handshake (the helper is unit-tested; `WS_URL` must equal the URL in the TwiML).
- Deployment to a public host (Render Blueprint is included but not deployed yet).
