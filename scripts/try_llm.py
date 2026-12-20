"""Live end-to-end check of RelaySession with the real Gemini API.

Usage:
    GEMINI_API_KEY=... python3 scripts/try_llm.py     # from the repo root
    GEMINI_MODEL=gemini-2.5-flash-lite (optional)

Runs two scripted phone calls from the same number:
  1) a first-time caller orders comfort food (shelf → remember → nightLog)
  2) the same caller calls again — the dokkaebi should remember the last order (tab)
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.llm import GeminiBrain  # noqa: E402
from app.memory import Store  # noqa: E402
from app.relay import RelaySession  # noqa: E402

PHONE = "+15555550101"

FIRST_CALL = [
    "오늘 회사에서 엄청 혼났어요. 잠이 안 와요.",
    "오늘 뭐 있어요?",
    "그럼 따뜻한 우동 하나랑 잔소리 없는 덕담 주세요. 매운 거 말고요.",
    "고마워요. 이제 자러 갈게요.",
]

SECOND_CALL = [
    "저 지난번에 왔었는데, 기억나세요?",
    "오늘은 뭐가 있어요?",
]

ENGLISH_CALL = [
    "Hi, I'm in Seoul and I can't sleep tonight. What do you have on the shelf?",
    "I'll take the warm udon. Thank you.",
]


def _phone_for(label: str) -> str:
    return PHONE if label.startswith("call") else "+15555550100"


async def run_call(brain: GeminiBrain, store: Store, turns: list[str], label: str, lang_hint: str | None = "ko") -> None:
    session = RelaySession(store=store, brain=brain, settings=Settings(database_path=":memory:"))
    await session.on_setup(
        {
            "type": "setup",
            "sessionId": label,
            "callSid": label,
            "from": _phone_for(label),
            "customParameters": {"lang": "ko"},
        }
    )
    print(f"\n===== {label} =====")
    for user_text in turns:
        result = await session.process_user_text(user_text, lang_hint=lang_hint)
        tools = ", ".join(
            f"{e['name']}" + (f"({e['args']})" if e.get("args") else "") for e in result.tool_events
        ) or "-"
        print(f"손님  > {user_text}")
        print(f"도깨비> {result.reply}")
        print(f"       [tools: {tools}]")
    await session.on_close()
    profile = store.get_caller(session.caller_hash) or {}
    print(f"[tab after call] nickname={profile.get('nickname')!r} last_order={profile.get('last_order')!r} next_note={profile.get('next_note')!r}")
    print(f"[calls] {store.stats()}")


async def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        print("GEMINI_API_KEY is not set — nothing to run.")
        raise SystemExit(2)
    settings = Settings(database_path=":memory:")
    model = os.environ.get("GEMINI_MODEL") or settings.gemini_model
    brain = GeminiBrain(api_key, model)
    print(f"model: {model}")
    store = Store(":memory:", "demo-pepper")
    await run_call(brain, store, FIRST_CALL, "call-1")
    await run_call(brain, store, SECOND_CALL, "call-2 (same number)")
    await run_call(brain, store, ENGLISH_CALL, "english-call", lang_hint=None)
    print("\n[ledger]")
    for row in store.recent_ledger(10):
        print("  ", row["created_at"][11:16], row["line_ko"])


if __name__ == "__main__":
    asyncio.run(main())
