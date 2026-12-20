import asyncio
import json

from app.config import Settings
from app.llm import Brain, FallbackBrain
from app.memory import Store
from app.relay import RelaySession, chunk_text, detect_lang

PHONE = "+15555550100"


def make_session(store=None, sent=None, brain=None):
    store = store or Store(":memory:", "test-pepper")

    async def send(msg):
        if sent is not None:
            sent.append(msg)

    session = RelaySession(
        store=store,
        brain=brain or FallbackBrain(),
        send=send,
        settings=Settings(database_path=":memory:"),
    )
    return session, store, sent if sent is not None else []


async def setup(session, phone=PHONE, lang="ko"):
    await session.on_setup(
        {
            "type": "setup",
            "sessionId": "VX-test",
            "callSid": "CA-test",
            "from": phone,
            "to": "+15550001",
            "customParameters": {"lang": lang},
        }
    )


def test_detect_lang_and_chunks():
    assert detect_lang("오늘 잠이 안 와요") == "ko"
    assert detect_lang("I can't sleep") == "en"
    assert detect_lang("hello", hint="ko") == "ko"
    assert chunk_text("안녕 하세요") == ["안녕 ", "하세요"]
    assert "".join(chunk_text("가 나 다")) == "가 나 다"


def test_setup_and_shelf_turn():
    async def main():
        sent: list[dict] = []
        session, store, _ = make_session(sent=sent)
        await setup(session)
        assert session.caller_hash == store.hash_caller(PHONE)

        result = await session.on_prompt(
            {"type": "prompt", "voicePrompt": "오늘 뭐 있어요?", "lang": "ko", "last": True}
        )
        names = [e["name"] for e in result.tool_events]
        assert "shelf" in names
        tokens = [m for m in sent if m["type"] == "text"]
        assert tokens and tokens[-1]["last"] is True
        assert "".join(t["token"] for t in tokens) == result.reply
        assert "오늘은" in result.reply

    asyncio.run(main())


def test_guardrail_stops_the_llm_and_ends_the_session():
    class SpyBrain(Brain):
        name = "spy"

        async def reply(self, **kwargs):
            raise AssertionError("the LLM must never see a crisis utterance")

    async def main():
        sent: list[dict] = []
        session, store, _ = make_session(sent=sent, brain=SpyBrain())
        await setup(session)

        result = await session.on_prompt(
            {"type": "prompt", "voicePrompt": "그냥 죽고 싶어요", "lang": "ko", "last": True}
        )
        assert result.guardrail is True and result.ended is True
        assert "109" in result.reply and "1577-0199" in result.reply and "129" in result.reply
        end = [m for m in sent if m["type"] == "end"]
        assert len(end) == 1
        assert json.loads(end[0]["handoffData"])["reasonCode"] == "crisis-handoff"
        assert store.stats()["safety_events"] == 1
        # no ledger line, no memory for a crisis call
        assert store.recent_ledger() == []
        assert store.get_caller(session.caller_hash)["last_order"] == ""

    asyncio.run(main())


def test_english_guardrail_reply():
    async def main():
        sent: list[dict] = []
        session, store, _ = make_session(sent=sent)
        await setup(session, lang="en")
        result = await session.on_prompt(
            {"type": "prompt", "voicePrompt": "I want to die", "lang": "en", "last": True}
        )
        assert result.guardrail and "109" in result.reply

    asyncio.run(main())


def test_memory_across_two_calls():
    async def main():
        store = Store(":memory:", "test-pepper")
        sent1: list[dict] = []
        s1, _, _ = make_session(store=store, sent=sent1)
        await setup(s1)
        r1 = await s1.on_prompt(
            {"type": "prompt", "voicePrompt": "우동 하나 주문할게요", "lang": "ko", "last": True}
        )
        assert "remember" in [e["name"] for e in r1.tool_events]
        assert "nightLog" in [e["name"] for e in r1.tool_events]
        await s1.on_close()

        ledger = store.recent_ledger()
        assert len(ledger) == 1 and "우동" in ledger[0]["line_ko"]

        sent2: list[dict] = []
        s2, _, _ = make_session(store=store, sent=sent2)
        await setup(s2)
        assert s2.profile is not None and s2.profile["call_count"] == 2
        r2 = await s2.on_prompt(
            {"type": "prompt", "voicePrompt": "지난번에 왔었어요", "lang": "ko", "last": True}
        )
        tab_events = [e for e in r2.tool_events if e["name"] == "tab"]
        assert tab_events and tab_events[0]["result"]["visits"] == 2
        assert "우동" in r2.reply
        await s2.on_close()

    asyncio.run(main())


def test_language_switch_sends_language_message():
    async def main():
        sent: list[dict] = []
        session, _, _ = make_session(sent=sent)
        await setup(session, lang="ko")
        result = await session.on_prompt(
            {"type": "prompt", "voicePrompt": "hello, what do you have tonight?", "lang": "en", "last": True}
        )
        assert result.lang == "en"
        language_msgs = [m for m in sent if m["type"] == "language"]
        assert language_msgs and language_msgs[0]["ttsLanguage"] == "en-US"
        assert all(ord(c) < 128 for c in result.reply if c.isalpha())

    asyncio.run(main())


def test_partial_prompt_is_ignored():
    async def main():
        sent: list[dict] = []
        session, _, _ = make_session(sent=sent)
        await setup(session)
        result = await session.on_prompt(
            {"type": "prompt", "voicePrompt": "오늘", "lang": "ko", "last": False}
        )
        assert result.reply == "" and sent == []

    asyncio.run(main())


def test_interrupt_shortens_what_the_model_thinks_it_said():
    async def main():
        sent: list[dict] = []
        session, _, _ = make_session(sent=sent)
        await setup(session)
        await session.on_prompt(
            {"type": "prompt", "voicePrompt": "뭐 있어요?", "lang": "ko", "last": True}
        )
        full_reply = session.history[-1]["text"]
        await session.on_message(
            {"type": "interrupt", "utteranceUntilInterrupt": "오늘은 ", "durationUntilInterruptMs": 300}
        )
        assert session.interrupts == 1
        assert session.history[-1]["text"].startswith("오늘은 ")
        assert full_reply != session.history[-1]["text"]
        assert session.interrupted == "오늘은"

    asyncio.run(main())


def test_forget_erases_memory():
    async def main():
        store = Store(":memory:", "test-pepper")
        s, _, _ = make_session(store=store)
        await setup(s)
        await s.on_prompt({"type": "prompt", "voicePrompt": "식혜 주문할게", "lang": "ko", "last": True})
        await s.on_close()
        h = s.caller_hash
        assert store.get_caller(h)["last_order"] == "식혜"

        s2, _, _ = make_session(store=store)
        await setup(s2)
        r = await s2.on_prompt(
            {"type": "prompt", "voicePrompt": "내 기억은 다 잊어줘", "lang": "ko", "last": True}
        )
        assert "forget" in [e["name"] for e in r.tool_events]
        assert store.get_caller(h) is None

    asyncio.run(main())
