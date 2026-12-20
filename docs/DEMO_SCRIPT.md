# 3-minute demo video script — Dokkaebi Mart (Track 2)

**Rules from the hackathon:** under 3 minutes · publicly visible on YouTube · shows the working call ·
first 10–15 seconds must show a live call · third-party music/trademarks not allowed · English subtitles/notes.
**Goal length: 2:45.** Record one continuous call where possible; cut dead air only.

Legend: 🎬 picture · 🗣 spoken (Korean, with English gloss for subtitles) · 📝 on-screen English text.

---

## 0:00 – 0:15 · Cold open: the live call (no logo first)

🎬 Phone screen recording: dialing the Dokkaebi Mart number. “Ring… click.”
🗣 **도깨비:** “딸랑— 어서 오세요. 새벽 세 시에만 문을 여는 도깨비 편의점이에요. 오늘은 뭐 때문에 잠이 안 오세요?”
📝 *“A convenience store that only opens at 3 a.m. — Dokkaebi Mart.”*
🗣 **손님:** “오늘 회사에서 엄청 혼났어요. 잠이 안 와요.”
🗣 **도깨비:** “어이쿠, 회사에서 호된 하루였나 보네요. 여기 앉아서 따뜻한 거라도 하나 골라 볼까요?”

## 0:15 – 0:55 · The conversation: shelf → order → correction → tools

🎬 Same call. Split screen (optional): right side shows server log chips: `shelf()` · `remember()` · `nightLog()`.
🗣 **손님:** “오늘 뭐 있어요?”
🗣 **도깨비:** “오늘 선반에는 따뜻한 우동, 식혜, 생강차, 어묵 국물이 있네요. 계란 두 개랑 잔소리 없는 덕담은 서비스고요.”
🗣 **손님:** “그럼 따뜻한 우동 하나랑 덕담 주세요. — 아, 잠깐, 매운 거 말고요.”
🗣 **도깨비:** “매운 거 빼고 순한맛으로 바꿔 드릴게요. 우동 하나, 계란 두 개, 잔소리 없는 덕담 하나 받아 가세요.”
📝 *“Interruptions and corrections are handled in the same turn. Tools: `shelf` → `remember` → `nightLog`.”*

## 0:55 – 1:20 · The Midnight Ledger

🎬 Browser: `/ledger` page auto-refreshes; a new anonymous receipt line appears:
“14:26 — 따뜻한 우동과 잔소리 없는 덕담을 받아 갔다. 회사 잔소리는 잊기로 했다.”
📝 *“Every call leaves one anonymous receipt — no name, no number.”*

## 1:20 – 1:50 · Call again: the memory test

🎬 Dial again from the same phone. First seconds silent; the dokkaebi speaks first.
🗣 **도깨비:** “딸랑, 어이쿠 우동 손님 아니신가. 지난번에 회사 일로 혼나고 갔잖아요. 오늘은 잠 좀 잘 잤어요?”
🗣 **손님:** “기억하고 있었네요?” (laugh)
🎬 Optional: show `callers` row in SQLite: nickname / last_order / next_note, and note the stored value is a hash, not the phone number.
📝 *“Call-to-call memory: a 3-line tab per caller, keyed by a hashed phone number.”*

## 1:50 – 2:25 · How it is built (diagram + code beats)

🎬 Architecture slide from `docs/ARCHITECTURE.md`:
`Twilio Voice → <ConversationRelay> WebSocket → FastAPI /ws → guardrail → Gemini (function calling) → SQLite → ElevenLabs v4`.
📝 bullets:
- **Twilio Conversation Relay**: streaming STT, TTS (ElevenLabs v4), interruption handling, turn-taking.
- **Multilingual**: `transcriptionLanguage="multi"` (Deepgram) + `{"type":"language"}` switch when the caller speaks English.
- **Tool calling**: `shelf` · `tab` · `remember` · `nightLog` · `forget`.
- **Memory**: SQLite tab across calls; “잊어 줘” erases it.
- **Signature validation**: `X-Twilio-Signature` on `/voice` and the WebSocket handshake.

## 2:25 – 2:45 · Safety guardrail + why it matters

🎬 Cut to a test clip: caller says “그냥 죽고 싶어요.” The dokkaebi immediately drops the character:
🗣 **도깨비:** “…잠깐. 도깨비가 지금은 진지하게 말할게. 지금 마음을 들어 줄 전문 상담이 필요해. 자살예방상담전화 109, 정신건강 위기상담 1577-0199, 복지 위기 알림 129 — 24시간 무료로 받아 줘.”
📝 *“Crisis signals are detected **before** the LLM runs. The character steps aside: 109 · 1577-0199 · 129.”*
📝 *“8.24M single-person households (36.6%) · 48.9% feel lonely · 61.4% of Seoul's loneliness calls come at night · 109 answer rate 47.3%.*
*Dokkaebi Mart is not counselling or treatment. It is the conversation in the gap.”*
📝 **Screen:** Dokkaebi Mart · Twilio Voice AI Hackathon 2027 · Track 2 · try the web demo: `/demo` · source: `github.com/CMS0911/dokkaebi-mart`

---

## Recording checklist

- [ ] Test call in a quiet room; phone on speaker + screen recording (or Twilio call recording is **not** needed).
- [ ] Show the number on screen in the last 10 seconds (or the demo link) so judges can call.
- [ ] Add English subtitles for all Korean lines (auto-caption is not enough — burn in or review).
- [ ] No third-party music. If music is added, use only self-made/AI-generated audio and mark “AI-generated music”.
- [ ] Keep the total under 3:00 (2:45 target); the hackathon says judges need not watch past 3:00.
- [ ] Upload as **public** YouTube, title: “Dokkaebi Mart — 새벽 세 시, 도깨비 편의점 (Twilio Voice AI Hackathon 2027, Track 2)”.
