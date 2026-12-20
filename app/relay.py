"""Conversation Relay session logic (transport-agnostic).

Twilio's Conversation Relay sends JSON over a WebSocket:

    {"type": "setup",  "sessionId", "callSid", "from", "to", "customParameters", ...}
    {"type": "prompt", "voicePrompt": "...", "lang": "ko", "last": true}
    {"type": "interrupt", "utteranceUntilInterrupt": "...", "durationUntilInterruptMs": 460}

and we answer with:

    {"type": "text", "token": "...", "last": false/true}
    {"type": "language", "ttsLanguage": "en-US"}           (when the caller switches language)
    {"type": "end", "handoffData": "{...}"}                (after a crisis guardrail hit)

The same class serves the browser demo (/api/chat) by passing send=None.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from . import guardrail
from .config import Settings
from .llm import Brain
from .memory import Store, now_kst
from .persona import (
    LEDGER_TEMPLATE_EN,
    LEDGER_TEMPLATE_KO,
    build_system_prompt,
)
from .tools import (
    forget_everything,
    format_caller_tab,
    remember,
    tab_for,
    todays_shelf,
    write_night_log,
)

log = logging.getLogger("dokkaebi.relay")

SendFn = Callable[[dict[str, Any]], Awaitable[None]]


def detect_lang(text: str, hint: str | None = None) -> str:
    """'ko' or 'en'. Twilio's detected language hint wins; otherwise look at the text."""
    if hint:
        h = hint.strip().lower()
        if h.startswith("ko"):
            return "ko"
        if h.startswith("en"):
            return "en"
    hangul = len(re.findall(r"[가-힣]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if hangul and hangul >= max(1, latin // 2):
        return "ko"
    if latin and not hangul:
        return "en"
    return "ko"


def lang_code(lang: str) -> str:
    return "en-US" if lang == "en" else "ko-KR"


def chunk_text(text: str) -> list[str]:
    """Split a reply into TTS token chunks, keeping punctuation and spaces."""
    parts = re.findall(r"\S+\s*", text or "")
    return parts or ([text] if text else [])


@dataclass
class TurnResult:
    reply: str = ""
    lang: str = "ko"
    guardrail: bool = False
    ended: bool = False
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    emitted: list[dict[str, Any]] = field(default_factory=list)


class RelaySession:
    def __init__(
        self,
        *,
        store: Store,
        brain: Brain,
        send: SendFn | None = None,
        settings: Settings | None = None,
    ):
        self.store = store
        self.brain = brain
        self.send = send
        self.settings = settings or Settings()

        self.session_id = ""
        self.call_sid = ""
        self.phone = ""
        self.custom: dict[str, Any] = {}
        self.caller_hash = ""
        self.call_id: int | None = None

        self.history: list[dict[str, str]] = []
        self.lang = "ko"
        self.turns = 0
        self.interrupts = 0
        self.interrupted: str | None = None

        self.safety_triggered = False
        self.outcome = "normal"
        self.ended = False
        self._closed = False
        self._memory_saved = False
        self._ledger_written = False
        self._forgotten = False

        self.emitted: list[dict[str, Any]] = []
        self.tool_events: list[dict[str, Any]] = []
        self.profile: dict[str, Any] | None = None
        self._profile_before: dict[str, Any] = {}

    # ------------------------------------------------------------------ output
    async def _emit(self, message: dict[str, Any]) -> None:
        self.emitted.append(message)
        if self.send is not None:
            await self.send(message)

    async def _send_tokens(self, text: str) -> list[dict[str, Any]]:
        pieces = chunk_text(text)
        sent: list[dict[str, Any]] = []
        for i, piece in enumerate(pieces):
            message = {"type": "text", "token": piece, "last": i == len(pieces) - 1}
            await self._emit(message)
            sent.append(message)
        return sent

    # ------------------------------------------------------------- Twilio input
    async def on_message(self, msg: dict[str, Any]) -> TurnResult | None:
        mtype = msg.get("type")
        if mtype == "setup":
            await self.on_setup(msg)
            return None
        if mtype == "prompt":
            return await self.on_prompt(msg)
        if mtype == "interrupt":
            await self.on_interrupt(msg)
            return None
        if mtype == "error":
            log.warning("Conversation Relay error: %s", msg.get("description"))
            return None
        # dtmf / info / speaker-events → ignored in this prototype
        return None

    async def on_setup(self, msg: dict[str, Any]) -> None:
        self.session_id = str(msg.get("sessionId") or self.session_id or uuid.uuid4().hex)
        self.call_sid = str(msg.get("callSid") or "")
        self.phone = str(msg.get("from") or msg.get("caller") or "anonymous")
        self.custom = msg.get("customParameters") or {}
        if not self.caller_hash:
            self.caller_hash = self.store.hash_caller(self.phone)
        hint = str(self.custom.get("lang") or "").lower()
        if hint.startswith("en"):
            self.lang = "en"
        self._profile_before = self.store.get_caller(self.caller_hash) or {}
        self.call_id = self.store.note_call_start(self.caller_hash, lang_code(self.lang))
        self.profile = self.store.get_caller(self.caller_hash)
        log.info("call started session=%s hash=%s", self.session_id, self.caller_hash)

    async def on_prompt(self, msg: dict[str, Any]) -> TurnResult:
        text = str(msg.get("voicePrompt") or "").strip()
        return await self.process_user_text(text, lang_hint=msg.get("lang"), last=bool(msg.get("last", True)))

    async def on_interrupt(self, msg: dict[str, Any]) -> None:
        self.interrupts += 1
        heard = str(msg.get("utteranceUntilInterrupt") or "").strip()
        self.interrupted = heard or None
        # What the caller actually heard is all the model is allowed to assume it said.
        if heard and self.history and self.history[-1].get("role") == "model":
            self.history[-1]["text"] = heard + " …"

    # ------------------------------------------------------------------- turns
    async def process_user_text(
        self, text: str, *, lang_hint: str | None = None, last: bool = True
    ) -> TurnResult:
        text = (text or "").strip()
        if not text or not last:
            return TurnResult()

        lang = detect_lang(text, lang_hint)
        emitted: list[dict[str, Any]] = []
        if lang_code(lang) != lang_code(self.lang):
            self.lang = lang
            switch = {"type": "language", "ttsLanguage": lang_code(lang)}
            await self._emit(switch)
            emitted.append(switch)

        # 1) Crisis guardrail — checked before the LLM ever sees the words.
        hit = guardrail.check(text)
        if hit is not None:
            return await self._handle_guardrail(text, lang, hit, emitted)

        # 2) Normal turn: the dokkaebi answers through the brain (LLM + tools).
        self.history.append({"role": "user", "text": text})
        system = build_system_prompt(
            now_kst=now_kst(),
            lang=lang,
            caller_context=format_caller_tab(tab_for(self.store, self.caller_hash)),
            interrupted=self.interrupted,
        )
        self.interrupted = None

        events_before = len(self.tool_events)
        result = await self.brain.reply(
            system=system,
            history=self.history[:-1],
            user_text=text,
            exec_tool=self._run_tool,
        )
        reply = (result.text or "").strip() or "…허허."
        tokens = await self._send_tokens(reply)
        emitted.extend(tokens)
        self.history.append({"role": "model", "text": reply})
        self.turns += 1

        # keep the prompt small on long calls
        limit = self.settings.max_history_turns * 2
        if len(self.history) > limit:
            self.history = self.history[-limit:]

        new_events = self.tool_events[events_before:]
        return TurnResult(
            reply=reply,
            lang=lang,
            tool_events=new_events,
            emitted=emitted,
        )

    async def _handle_guardrail(
        self, text: str, lang: str, hit: guardrail.GuardrailHit, emitted: list[dict[str, Any]]
    ) -> TurnResult:
        self.safety_triggered = True
        self.outcome = "crisis-handoff"
        self.store.add_safety_event(self.caller_hash, hit.category)

        reply = guardrail.reply_for(lang)
        tokens = await self._send_tokens(reply)
        emitted.extend(tokens)
        end_msg = {
            "type": "end",
            "handoffData": json.dumps(guardrail.HANDOFF_DATA, ensure_ascii=False),
        }
        await self._emit(end_msg)
        emitted.append(end_msg)

        self.history.append({"role": "user", "text": text})
        self.history.append({"role": "model", "text": reply})
        self.turns += 1
        self.ended = True
        if self.call_id is not None:
            self.store.note_call_end(self.call_id, outcome=self.outcome, turns=self.turns, summary="crisis handoff")
        log.warning("guardrail hit category=%s session=%s", hit.category, self.session_id)
        return TurnResult(reply=reply, lang=lang, guardrail=True, ended=True, emitted=emitted)

    # ------------------------------------------------------------------- tools
    def _run_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        args = args or {}
        if name == "shelf":
            result = todays_shelf()
        elif name == "tab":
            result = tab_for(self.store, self.caller_hash)
        elif name == "remember":
            result = remember(
                self.store,
                self.caller_hash,
                nickname=str(args.get("nickname", "")),
                last_order=str(args.get("last_order", "")),
                next_note=str(args.get("next_note", "")),
            )
            self._memory_saved = True
        elif name == "nightLog":
            result = write_night_log(self.store, str(args.get("line", "")), lang_code(self.lang))
            self._ledger_written = bool(result.get("written"))
        elif name == "forget":
            result = forget_everything(self.store, self.caller_hash)
            self._forgotten = True
        else:
            result = {"error": f"unknown tool: {name}"}
        self.tool_events.append({"name": name, "args": args, "result": result})
        return result

    # --------------------------------------------------------------- wrap-up
    async def on_close(self) -> None:
        """Call ended (hang-up or disconnect): save the 3-line memory and close the call."""
        if self._closed:
            return
        self._closed = True
        if self.call_id is None:
            return

        if self.outcome == "normal" and not self._forgotten:
            if not self._memory_saved and self.turns >= 1:
                summary: dict[str, str] | None = None
                try:
                    summary = await self.brain.summarize(
                        history=self.history, lang=self.lang, previous=self.store.get_caller(self.caller_hash) or {}
                    )
                except Exception as exc:  # never let memory saving break the hang-up path
                    log.warning("summarize failed: %s", exc)
                if summary:
                    self.store.save_memory(
                        self.caller_hash,
                        nickname=summary.get("nickname", ""),
                        last_order=summary.get("last_order", ""),
                        next_note=summary.get("next_note", ""),
                    )
                    self._memory_saved = True

            profile = self.store.get_caller(self.caller_hash) or {}
            order_changed = profile.get("last_order", "") != self._profile_before.get("last_order", "")
            if not self._ledger_written and self.turns >= 1 and profile.get("last_order") and order_changed:
                order = profile["last_order"]
                if self.lang == "en":
                    self.store.add_ledger(line_en=LEDGER_TEMPLATE_EN.format(order=order))
                else:
                    self.store.add_ledger(line_ko=LEDGER_TEMPLATE_KO.format(order=order))
                self._ledger_written = True

        profile = self.store.get_caller(self.caller_hash) or {}
        summary_line = f"{profile.get('last_order', '')} / {profile.get('next_note', '')}".strip(" /")
        self.store.note_call_end(
            self.call_id, outcome=self.outcome, turns=self.turns, summary=summary_line
        )
        log.info("call closed session=%s turns=%s outcome=%s", self.session_id, self.turns, self.outcome)
