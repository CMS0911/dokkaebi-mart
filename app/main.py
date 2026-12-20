"""FastAPI app: Twilio Conversation Relay endpoint + browser demo + Midnight Ledger."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .llm import make_brain
from .memory import Store
from .persona import GREETING_EN, GREETING_KO
from .relay import RelaySession
from .twiml import (
    build_after_call_twiml,
    build_blocked_twiml,
    build_conversation_relay_twiml,
    validate_twilio_signature,
)

log = logging.getLogger("dokkaebi.main")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    store = Store(settings.database_path, settings.caller_hash_pepper)
    brain = make_brain(settings)

    app = FastAPI(
        title="Dokkaebi Mart — 새벽 세 시, 도깨비 편의점",
        version="0.1.0",
        description="A voice-first NPC (Twilio Voice AI Hackathon 2027, Track 2).",
    )
    app.state.settings = settings
    app.state.store = store
    app.state.brain = brain
    app.state.demo_sessions = {}

    # ---------------------------------------------------------------- basic
    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse(
            {"ok": True, "service": "dokkaebi-mart", "brain": brain.name, "gemini_configured": bool(settings.gemini_api_key)}
        )

    @app.get("/api/stats")
    async def api_stats() -> JSONResponse:
        return JSONResponse({"stats": store.stats(), "brain": brain.name})

    @app.get("/api/ledger")
    async def api_ledger(limit: int = 30) -> JSONResponse:
        rows = store.recent_ledger(limit=max(1, min(limit, 100)))
        for row in rows:
            row["time"] = row["created_at"][11:16] if len(row.get("created_at", "")) >= 16 else ""
        return JSONResponse({"lines": rows, "count": len(rows)})

    # ---------------------------------------------------------------- pages
    @app.get("/", include_in_schema=False)
    async def landing() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/demo", include_in_schema=False)
    async def demo_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "demo.html")

    @app.get("/ledger", include_in_schema=False)
    async def ledger_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "ledger.html")

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # ------------------------------------------------------------ Twilio voice
    async def _request_params(request: Request) -> dict[str, str]:
        params = {k: str(v) for k, v in request.query_params.items()}
        if request.method in ("POST", "PUT", "PATCH"):
            try:
                form = await request.form()
                params.update({k: str(v) for k, v in form.items()})
            except Exception:  # not a form body (e.g. JSON) — query params are enough
                pass
        return params

    def _signature_ok(request: Request, params: dict[str, str]) -> bool:
        if not (settings.require_signature and settings.twilio_auth_token):
            return True
        signature = request.headers.get("x-twilio-signature")
        return validate_twilio_signature(settings.twilio_auth_token, signature, str(request.url), params)

    @app.api_route("/voice", methods=["GET", "POST"])
    async def voice(request: Request) -> Response:
        params = await _request_params(request)
        if not _signature_ok(request, params):
            log.warning("rejected /voice with invalid Twilio signature")
            raise HTTPException(status_code=403, detail="invalid Twilio signature")

        lang = (params.get("lang") or "ko").lower()
        caller = params.get("From", "")
        if settings.allowed_callers and caller not in settings.allowed_callers:
            return Response(build_blocked_twiml(lang=lang), media_type="application/xml")

        greeting = GREETING_EN if lang.startswith("en") else GREETING_KO
        action_url = settings.public_base_url + "/voice/after"
        twiml = build_conversation_relay_twiml(
            settings=settings,
            ws_url=settings.effective_ws_url(),
            action_url=action_url,
            greeting=greeting,
            lang=lang,
        )
        return Response(twiml, media_type="application/xml")

    @app.post("/voice/after")
    async def voice_after(request: Request) -> Response:
        params = await _request_params(request)
        handoff = params.get("HandoffData", "")
        crisis = "crisis-handoff" in handoff
        lang = (params.get("lang") or "ko").lower()
        return Response(build_after_call_twiml(crisis=crisis, lang=lang), media_type="application/xml")

    @app.websocket("/ws")
    async def conversation_relay_socket(websocket: WebSocket) -> None:
        # Conversation Relay signs the handshake with X-Twilio-Signature (same scheme as webhooks).
        if settings.require_signature and settings.twilio_auth_token:
            signature = websocket.headers.get("x-twilio-signature")
            if not validate_twilio_signature(
                settings.twilio_auth_token, signature, settings.effective_ws_url()
            ):
                log.warning("rejected Conversation Relay websocket: bad signature")
                await websocket.close(code=1008)
                return

        await websocket.accept()

        async def send(message: dict) -> None:
            await websocket.send_json(message)

        session = RelaySession(store=store, brain=brain, send=send, settings=settings)
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    message = __import__("json").loads(raw)
                except Exception:
                    continue
                await session.on_message(message)
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("websocket error: %s", exc)
        finally:
            try:
                await session.on_close()
            except Exception:  # pragma: no cover
                log.exception("on_close failed")

    # ------------------------------------------------------------ web demo API
    demo_sessions: dict[str, RelaySession] = app.state.demo_sessions

    @app.post("/api/demo/start")
    async def demo_start(payload: dict | None = None) -> JSONResponse:
        payload = payload or {}
        caller = str(payload.get("caller") or uuid.uuid4().hex)[:64]
        session_id = uuid.uuid4().hex
        session = RelaySession(store=store, brain=brain, settings=settings, send=None)
        await session.on_setup(
            {
                "sessionId": session_id,
                "callSid": "WEB-" + session_id[:12],
                "from": "web:" + caller,
                "customParameters": {"lang": str(payload.get("lang") or "ko")},
            }
        )
        demo_sessions[session_id] = session
        greeting = GREETING_EN if session.lang == "en" else GREETING_KO
        return JSONResponse({"session_id": session_id, "greeting": greeting, "lang": session.lang})

    @app.post("/api/chat")
    async def api_chat(payload: dict) -> JSONResponse:
        session_id = str(payload.get("session_id") or "")
        text = str(payload.get("message") or "")
        session = demo_sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found — call /api/demo/start first")
        result = await session.process_user_text(text, lang_hint=payload.get("lang"))
        return JSONResponse(
            {
                "reply": result.reply,
                "lang": result.lang,
                "guardrail": result.guardrail,
                "ended": result.ended,
                "tool_events": [
                    {"name": e["name"], "args": e.get("args", {})} for e in result.tool_events
                ],
            }
        )

    @app.post("/api/demo/end")
    async def demo_end(payload: dict) -> JSONResponse:
        session_id = str(payload.get("session_id") or "")
        session = demo_sessions.pop(session_id, None)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        await session.on_close()
        tab = store.get_caller(session.caller_hash) or {}
        return JSONResponse({"ok": True, "turns": session.turns, "tab": tab})

    return app


app = create_app()
