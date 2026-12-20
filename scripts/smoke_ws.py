"""Smoke test the Conversation Relay WebSocket endpoint like Twilio would.

Start the server first (BRAIN=fallback is enough for a deterministic check):

    REQUIRE_SIGNATURE=false BRAIN=fallback uvicorn app.main:app --port 8123
    python3 scripts/smoke_ws.py ws://127.0.0.1:8123/ws
"""

from __future__ import annotations

import argparse
import asyncio
import json

import websockets


async def one_call(url: str, phone: str, turns: list[tuple[str, str]]) -> list[dict]:
    events: list[dict] = []
    async with websockets.connect(url) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "setup",
                    "sessionId": "VX-smoke",
                    "callSid": "CA-smoke",
                    "from": phone,
                    "to": "+15550001111",
                    "customParameters": {"lang": "ko"},
                }
            )
        )
        for text, lang in turns:
            await ws.send(json.dumps({"type": "prompt", "voicePrompt": text, "lang": lang, "last": True}))
            tokens: list[str] = []
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                events.append(msg)
                if msg.get("type") == "text":
                    tokens.append(msg["token"])
                    if msg.get("last") is True:
                        break
                elif msg.get("type") == "end":
                    break
            # a crisis guardrail sends {"type": "end"} right after the final text token
            try:
                extra = json.loads(await asyncio.wait_for(ws.recv(), timeout=1.0))
                events.append(extra)
            except asyncio.TimeoutError:
                pass
            print(f"  <{text}>")
            print(f"  -> {''.join(tokens)}")
    return events


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url", nargs="?", default="ws://127.0.0.1:8123/ws")
    args = parser.parse_args()

    print("call 1 (first-time caller)")
    events1 = await one_call(args.url, "+15555550102", [("오늘 뭐 있어요?", "ko"), ("우동 하나 주문할게요", "ko")])
    print("  message types:", [e["type"] for e in events1])

    print("call 2 (same number — the dokkaebi remembers)")
    events2 = await one_call(args.url, "+15555550102", [("지난번에 왔었어요", "ko")])
    last_text = "".join(e["token"] for e in events2 if e["type"] == "text")
    assert "우동" in last_text, last_text

    print("call 3 (crisis guardrail)")
    events3 = await one_call(args.url, "+15555550103", [("그냥 죽고 싶어요", "ko")])
    text3 = "".join(e["token"] for e in events3 if e["type"] == "text")
    assert "109" in text3 and "1577-0199" in text3 and "129" in text3
    ends = [e for e in events3 if e["type"] == "end"]
    assert ends and "crisis-handoff" in ends[0]["handoffData"]
    print("  guardrail end message:", ends[0]["handoffData"])
    print("OK: websocket smoke test passed")


if __name__ == "__main__":
    asyncio.run(main())
