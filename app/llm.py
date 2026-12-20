"""Brains for the dokkaebi: Gemini (live) and a deterministic offline fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from .config import Settings
from .tools import TOOL_DECLARATIONS

log = logging.getLogger("dokkaebi.brain")

# exec_tool(name, args) -> JSON-serialisable result dict
ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]


@dataclass
class BrainResult:
    text: str
    tool_events: list[dict[str, Any]] = field(default_factory=list)


class Brain:
    name = "base"

    async def reply(
        self, *, system: str, history: list[dict[str, str]], user_text: str, exec_tool: ToolRunner
    ) -> BrainResult:  # pragma: no cover - interface
        raise NotImplementedError

    async def summarize(
        self, *, history: list[dict[str, str]], lang: str, previous: dict[str, Any] | None = None
    ) -> dict[str, str] | None:
        return None


# ---------------------------------------------------------------------------
# Gemini via the REST API (no SDK dependency)
# ---------------------------------------------------------------------------

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

_OFFLINE_LINE_KO = "어이쿠, 도깨비 전화선에 안개가 꼈네요. 조금 있다가 다시 한번 말해 줄래요?"
_OFFLINE_LINE_EN = "Huh, some fog got into the goblin phone line. Could you say that again in a moment?"


class GeminiBrain(Brain):
    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash-lite", timeout: float = 20.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _endpoint(self) -> str:
        return GEMINI_ENDPOINT.format(model=self.model)

    def _generation_config(self, **overrides: Any) -> dict[str, Any]:
        cfg: dict[str, Any] = {"temperature": 0.9, "maxOutputTokens": 256, **overrides}
        # Keep voice replies fast. Gemini 2.5 accepts a thinking budget; Gemini 3 uses a thinking level.
        if "2.5" in self.model:
            cfg["thinkingConfig"] = {"thinkingBudget": 0}
        elif self.model.startswith("gemini-3"):
            cfg["thinkingConfig"] = {"thinkingLevel": "low"}
        return cfg

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"x-goog-api-key": self.api_key, "content-type": "application/json"}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(self._endpoint(), headers=headers, json=body)
            if r.status_code == 429:  # free-tier bursts: wait a beat and try once more
                await asyncio.sleep(1.5)
                r = await client.post(self._endpoint(), headers=headers, json=body)
            r.raise_for_status()
            return r.json()

    @staticmethod
    def _to_contents(history: list[dict[str, str]], user_text: str) -> list[dict[str, Any]]:
        contents: list[dict[str, Any]] = []
        for turn in history:
            role = "model" if turn.get("role") == "model" else "user"
            text = (turn.get("text") or "").strip()
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
        contents.append({"role": "user", "parts": [{"text": user_text}]})
        return contents

    async def reply(
        self, *, system: str, history: list[dict[str, str]], user_text: str, exec_tool: ToolRunner
    ) -> BrainResult:
        contents = self._to_contents(history, user_text)
        tool_events: list[dict[str, Any]] = []
        try:
            for _ in range(4):  # allow up to 3 tool round-trips
                body = {
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": contents,
                    "tools": [{"functionDeclarations": TOOL_DECLARATIONS}],
                    "generationConfig": self._generation_config(),
                }
                data = await self._post(body)
                candidate = (data.get("candidates") or [{}])[0]
                parts = (candidate.get("content") or {}).get("parts") or []
                calls = [p["functionCall"] for p in parts if "functionCall" in p]
                texts = [p.get("text", "") for p in parts if p.get("text")]
                if calls:
                    contents.append({"role": "model", "parts": parts})
                    response_parts: list[dict[str, Any]] = []
                    for call in calls:
                        name = call.get("name", "")
                        args = call.get("args") or {}
                        result = exec_tool(name, args)
                        tool_events.append({"name": name, "args": args, "result": result})
                        response_parts.append(
                            {"functionResponse": {"name": name, "response": {"result": result}}}
                        )
                    contents.append({"role": "user", "parts": response_parts})
                    continue
                text = "".join(texts).strip()
                if text:
                    return BrainResult(text=text, tool_events=tool_events)
                break
        except Exception as exc:  # network / quota / schema problem → never drop the call
            log.warning("Gemini call failed: %s", exc)
            ko = bool(re.search(r"[가-힣]", user_text))
            return BrainResult(_OFFLINE_LINE_KO if ko else _OFFLINE_LINE_EN, tool_events)
        ko = bool(re.search(r"[가-힣]", user_text))
        return BrainResult(_OFFLINE_LINE_KO if ko else _OFFLINE_LINE_EN, tool_events)

    async def summarize(
        self, *, history: list[dict[str, str]], lang: str, previous: dict[str, Any] | None = None
    ) -> dict[str, str] | None:
        """Ask Gemini for the three-line memory after a call (nickname · order · note)."""
        transcript = "\n".join(
            ("손님" if t.get("role") != "model" else "도깨비") + ": " + (t.get("text") or "")
            for t in history[-16:]
        )
        prev = {
            "nickname": (previous or {}).get("nickname", ""),
            "last_order": (previous or {}).get("last_order", ""),
            "next_note": (previous or {}).get("next_note", ""),
        }
        prompt = (
            "Below is a phone call transcript from a late-night convenience-store character called "
            "Dokkaebi Mart. Write the shopkeeper's memory of this caller as JSON only, with keys "
            '"nickname", "last_order", "next_note". Keep each value to one short Korean sentence '
            "(use empty string when unknown). PREVIOUS MEMORY (keep these values unless tonight's call "
            "gives new information — do not erase a real order with 'still choosing'): "
            + json.dumps(prev, ensure_ascii=False)
            + "\n\n"
            + transcript
        )
        try:
            body = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": self._generation_config(
                    temperature=0.3, maxOutputTokens=160, responseMimeType="application/json"
                ),
            }
            data = await self._post(body)
            text = ""
            for part in ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
                text += part.get("text", "")
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return {
                    "nickname": str(parsed.get("nickname", ""))[:40],
                    "last_order": str(parsed.get("last_order", ""))[:120],
                    "next_note": str(parsed.get("next_note", ""))[:200],
                }
        except Exception as exc:
            log.warning("Gemini summarize failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Offline fallback brain — for tests, demos without an API key, and outages
# ---------------------------------------------------------------------------

_ORDER_WORDS = [
    "우동", "식혜", "단팥죽", "호떡", "어묵", "바나나우유", "미숫가루", "대추차",
    "생강차", "컵라면", "라면", "주먹밥", "옥수수", "계란", "덕담",
]
_ORDER_WORDS_EN = ["udon", "sikhye", "porridge", "hotteok", "broth", "banana milk", "tea", "noodles", "rice ball", "soup", "egg"]


class FallbackBrain(Brain):
    """Small deterministic brain. No network, no API key."""

    name = "fallback"

    async def reply(
        self, *, system: str, history: list[dict[str, str]], user_text: str, exec_tool: ToolRunner
    ) -> BrainResult:
        text = (user_text or "").strip()
        low = text.lower()
        ko = bool(re.search(r"[가-힣]", text))
        events: list[dict[str, Any]] = []

        def run(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
            result = exec_tool(name, args or {})
            events.append({"name": name, "args": args or {}, "result": result})
            return result

        # 「잊어 줘」
        if any(k in low for k in ["잊어", "잊어줘", "삭제해", "forget me", "forget about me", "delete my"]):
            run("forget")
            return BrainResult(
                "다 잊었어요. 오늘 밤의 도깨비 편의점도 여기서 닫을게요. 잘 자요."
                if ko
                else "All forgotten. The shop closes on your tab tonight. Sleep well.",
                events,
            )

        # 「뭐 있어?」 → today's shelf
        if any(k in low for k in ["뭐 있어", "뭐있어", "메뉴", "추천", "what do you have", "what's on the shelf", "menu"]):
            shelf = run("shelf")
            first = shelf["items"][0]
            if ko:
                reply = f"오늘은 {first['ko']}이 들어왔어요. {first['note_ko']} 게다가 잔소리 없는 덕담은 늘 서비스예요."
            else:
                reply = f"Tonight we have {first['en']}. {first['note_en']} And one gentle word is always on the house."
            return BrainResult(reply, events)

        # 「지난번…」 → the caller's tab
        if any(k in low for k in ["지난번", "또 왔", "기억나", "last time", "remember me", "my usual"]):
            tab = run("tab")
            if tab.get("first_visit"):
                return BrainResult(
                    "어? 처음 오신 손님이네요. 어서 오세요, 오늘은 뭐 때문에 잠이 안 오세요?"
                    if ko
                    else "Hm, a first-time customer? Welcome. What's keeping you up tonight?",
                    events,
                )
            order = tab.get("last_order") or ("따뜻한 우동" if ko else "warm udon")
            nickname = tab.get("nickname") or ("손님" if ko else "friend")
            return BrainResult(
                f"어? {nickname}! 지난번엔 {order} 받아 가셨잖아요. 오늘도 그걸로 드릴까요?"
                if ko
                else f"Oh, {nickname}! Last time you took {order}. Same again tonight?",
                events,
            )

        # An order → remember + one anonymous receipt line
        matched = next((w for w in _ORDER_WORDS if w in text), None) or next(
            (w for w in _ORDER_WORDS_EN if w in low), None
        )
        if matched:
            if ko:
                run("remember", {"nickname": "손님", "last_order": matched, "next_note": f"다음엔 {matched} 기억해 주기"})
                run("nightLog", {"line": f"{matched}을 받아 갔다. 잔소리는 사양했다."})
                return BrainResult(f"{matched} 하나, 잔소리 없는 덕담까지 챙겨 드릴게요. 잠은 좀 오실지는 장담 못 해요.", events)
            run("remember", {"nickname": "friend", "last_order": matched, "next_note": f"remember the {matched}"})
            run("nightLog", {"line": f"took home {matched} and one gentle word."})
            return BrainResult(f"One {matched}, and one gentle word with it. Sweet dreams, or at least quiet ones.", events)

        if ko:
            return BrainResult("허허, 그래서 오늘은 무슨 일로 잠이 안 오세요? 한 숟갈씩 들어 보세요.", events)
        return BrainResult("Heh. So what's keeping you up tonight? Tell me a little.", events)

    async def summarize(
        self, *, history: list[dict[str, str]], lang: str, previous: dict[str, Any] | None = None
    ) -> dict[str, str] | None:
        joined = " ".join(t.get("text", "") for t in history)
        matched = next((w for w in _ORDER_WORDS if w in joined), None) or next(
            (w for w in _ORDER_WORDS_EN if w in joined.lower()), None
        )
        if not matched:
            return None
        return {"nickname": "손님", "last_order": matched, "next_note": f"다음엔 {matched} 기억하기"}


# ---------------------------------------------------------------------------

def make_brain(settings: Settings) -> Brain:
    choice = (settings.brain or "auto").lower()
    if choice == "fallback":
        return FallbackBrain()
    if settings.gemini_api_key:
        return GeminiBrain(settings.gemini_api_key, settings.gemini_model)
    if choice == "gemini":
        raise RuntimeError("BRAIN=gemini but GEMINI_API_KEY is empty")
    return FallbackBrain()
