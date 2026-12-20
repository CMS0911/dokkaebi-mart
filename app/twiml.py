"""TwiML builders and Twilio request-signature validation."""

from __future__ import annotations

import base64
import hashlib
import hmac
from xml.sax.saxutils import escape, quoteattr

from .config import Settings

HINTS_KO = "도깨비,편의점,새벽,우동,식혜,덕담,영수증,장부,잔소리,계란,호떡"
HINTS_EN = "Dokkaebi Mart,comfort order,midnight ledger,udon,gentle word"
HINTS = HINTS_KO + "," + HINTS_EN


def _supports_auto_language_detection(settings: Settings) -> bool:
    """Automatic language detection ('multi') requires Deepgram STT + ElevenLabs TTS."""
    return (
        settings.twilio_transcription_provider.lower() == "deepgram"
        and settings.twilio_tts_provider.lower() == "elevenlabs"
    )


def build_conversation_relay_twiml(
    *,
    settings: Settings,
    ws_url: str,
    action_url: str,
    greeting: str,
    lang: str = "ko",
) -> str:
    """The <Connect><ConversationRelay> TwiML for an inbound call."""
    stt_language = "multi" if _supports_auto_language_detection(settings) else "ko-KR"
    attrs = " ".join(
        [
            f"url={quoteattr(ws_url)}",
            'language="ko-KR"',
            'ttsLanguage="ko-KR"',
            f"transcriptionLanguage={quoteattr(stt_language)}",
            f"ttsProvider={quoteattr(settings.twilio_tts_provider)}",
            f"voice={quoteattr(settings.twilio_voice)}",
            f"transcriptionProvider={quoteattr(settings.twilio_transcription_provider)}",
            'interruptible="any"',
            'welcomeGreetingInterruptible="any"',
            f"speechTimeout={quoteattr(settings.twilio_speech_timeout)}",
            f"welcomeGreeting={quoteattr(greeting)}",
            f"hints={quoteattr(HINTS)}",
        ]
    )

    language_children = (
        f'<Language code="ko-KR" ttsProvider={quoteattr(settings.twilio_tts_provider)} '
        f'voice={quoteattr(settings.twilio_voice)} '
        f'transcriptionProvider={quoteattr(settings.twilio_transcription_provider)}/>'
        f'<Language code="en-US" ttsProvider={quoteattr(settings.twilio_tts_provider)} '
        f'voice={quoteattr(settings.twilio_voice)} '
        f'transcriptionProvider={quoteattr(settings.twilio_transcription_provider)}/>'
    )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Connect action={quoteattr(action_url)}>"
        f"<ConversationRelay {attrs}>"
        f"{language_children}"
        f'<Parameter name="lang" value={quoteattr(lang)}/>'
        "</ConversationRelay>"
        "</Connect>"
        "</Response>"
    )


def build_after_call_twiml(*, crisis: bool, lang: str = "ko") -> str:
    """TwiML returned to <Connect action> once the Conversation Relay session ends."""
    if not crisis:
        return '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'
    if (lang or "").lower().startswith("en"):
        line = (
            "The dokkaebi shop is closed for tonight. Call 109 for suicide prevention, "
            "1577-0199 for mental-health crisis, or 129 for welfare crisis. They are open 24 hours, free."
        )
        return (
            '<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Say language="en-US">{escape(line)}</Say><Hangup/></Response>'
        )
    line = (
        "도깨비 가게는 여기까지예요. 자살예방상담전화 109, 정신건강 위기상담 1577-0199, "
        "복지 위기 알림 129가 24시간 무료로 이야기를 들어 줘요."
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        f'<Say language="ko-KR">{escape(line)}</Say><Hangup/></Response>'
    )


def build_blocked_twiml(*, lang: str = "ko") -> str:
    """Played when ALLOWED_CALLERS is set and an unknown number calls the live number."""
    if (lang or "").lower().startswith("en"):
        line = "Sorry, tonight the shop only takes calls from registered testers."
        return (
            '<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Say language="en-US">{escape(line)}</Say><Hangup/></Response>'
        )
    line = "죄송해요. 오늘 밤은 미리 등록된 테스트 손님만 받고 있어요."
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        f'<Say language="ko-KR">{escape(line)}</Say><Hangup/></Response>'
    )


# ---------------------------------------------------------------------------
# Twilio request signature (webhooks and the Conversation Relay handshake)
# ---------------------------------------------------------------------------

def compute_twilio_signature(auth_token: str, url: str, params: dict[str, str] | None = None) -> str:
    payload = url
    if params:
        for key in sorted(params):
            payload += key + params[key]
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def validate_twilio_signature(
    auth_token: str, signature: str | None, url: str, params: dict[str, str] | None = None
) -> bool:
    if not auth_token or not signature:
        return False
    expected = compute_twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)
