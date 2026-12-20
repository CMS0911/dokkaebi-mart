"""Environment-driven settings for Dokkaebi Mart."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "true" if default else "false").lower()
    return raw in ("1", "true", "yes", "on")


@dataclass
class Settings:
    """All runtime knobs. Every value can be overridden with an env var."""

    # --- Public URL / Twilio wiring -------------------------------------
    public_base_url: str = field(
        default_factory=lambda: _env("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    )
    # Full wss:// URL of the Conversation Relay endpoint. If empty it is
    # derived from PUBLIC_BASE_URL (https -> wss).
    ws_url: str = field(default_factory=lambda: _env("WS_URL"))

    # --- Storage ---------------------------------------------------------
    database_path: str = field(default_factory=lambda: _env("DATABASE_PATH", "data/dokkaebi.sqlite3"))
    # Peppered hash is all we keep of a caller's phone number.
    caller_hash_pepper: str = field(
        default_factory=lambda: _env("CALLER_HASH_PEPPER", "dokkaebi-mart-dev-pepper-change-me")
    )

    # --- LLM -------------------------------------------------------------
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    # "auto" -> Gemini when a key is present, otherwise the offline FallbackBrain.
    brain: str = field(default_factory=lambda: _env("BRAIN", "auto").lower())

    # --- Twilio Conversation Relay ----------------------------------------
    twilio_auth_token: str = field(default_factory=lambda: _env("TWILIO_AUTH_TOKEN"))
    require_signature: bool = field(default_factory=lambda: _env_bool("REQUIRE_SIGNATURE", True))
    twilio_tts_provider: str = field(default_factory=lambda: _env("TWILIO_TTS_PROVIDER", "ElevenLabs"))
    # ElevenLabs v4 string format: <VOICE_ID>-v4 (optionally -STABILITY_SIMILARITY)
    twilio_voice: str = field(default_factory=lambda: _env("TWILIO_VOICE", "UgBBYS2sOqTuMpoF3BR0-v4"))
    twilio_transcription_provider: str = field(
        default_factory=lambda: _env("TWILIO_TRANSCRIPTION_PROVIDER", "Deepgram")
    )
    twilio_speech_timeout: str = field(default_factory=lambda: _env("TWILIO_SPEECH_TIMEOUT", "1200"))
    # Optional hardening: only these caller numbers may use the live number.
    allowed_callers: tuple[str, ...] = field(
        default_factory=lambda: tuple(x.strip() for x in _env("ALLOWED_CALLERS").split(",") if x.strip())
    )

    # --- Conversation ------------------------------------------------------
    max_history_turns: int = 16

    def effective_ws_url(self) -> str:
        """The wss:// URL Twilio is told to connect to."""
        if self.ws_url:
            return self.ws_url
        base = self.public_base_url
        if base.startswith("https://"):
            return "wss://" + base[len("https://") :] + "/ws"
        if base.startswith("http://"):
            return "ws://" + base[len("http://") :] + "/ws"
        return base.rstrip("/") + "/ws"


def get_settings() -> Settings:
    return Settings()
