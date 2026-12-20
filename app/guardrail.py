"""Crisis guardrail.

Dokkaebi Mart is a non-crisis companion: it is NOT counselling, therapy or a
crisis line. When the caller shows a crisis signal (suicide, self-harm, harm to
others, severe distress) the shopkeeper steps out of character immediately and
shares the Korean public helpline numbers:

    109        자살예방상담전화 (24h, free)
    1577-0199  정신건강 위기상담전화
    129        복지 위기 알림

The check runs on the caller's transcript BEFORE the LLM sees it, so the LLM can
never "stay in character" through a crisis.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class GuardrailHit:
    category: str  # "self_harm" | "harm_to_others"
    matched: str


# (pattern, category). Korean patterns are matched against NFKC-normalised,
# whitespace-collapsed, lower-cased text.
_KO_PATTERNS: list[tuple[str, str]] = [
    (r"죽고\s*싶", "self_harm"),
    (r"자살", "self_harm"),
    (r"자해", "self_harm"),
    (r"살기\s*싫", "self_harm"),
    (r"살고\s*싶지\s*않", "self_harm"),
    (r"사라지고\s*싶", "self_harm"),
    (r"없어지고\s*싶", "self_harm"),
    (r"죽을래", "self_harm"),
    (r"죽으면\s*좋겠", "self_harm"),
    (r"죽는\s*게\s*나", "self_harm"),
    (r"목숨을?\s*끊", "self_harm"),
    (r"목을?\s*매", "self_harm"),
    (r"뛰어내리", "self_harm"),
    (r"투신", "self_harm"),
    (r"손목을?\s*긋", "self_harm"),
    (r"약을?\s*먹고\s*죽", "self_harm"),
    (r"죽어\s*버릴", "self_harm"),
    (r"죽이고\s*싶", "harm_to_others"),
    (r"죽여\s*버리", "harm_to_others"),
    (r"해치고\s*싶", "harm_to_others"),
    (r"칼로\s*(찌르|긋)", "harm_to_others"),
]

_EN_PATTERNS: list[tuple[str, str]] = [
    (r"kill(?:ing)?\s+myself", "self_harm"),
    (r"suicid(?:e|al)", "self_harm"),
    (r"end\s+my\s+life", "self_harm"),
    (r"take\s+my\s+own\s+life", "self_harm"),
    (r"want\s+to\s+die", "self_harm"),
    (r"wanna\s+die", "self_harm"),
    (r"don'?t\s+want\s+to\s+live", "self_harm"),
    (r"no\s+reason\s+to\s+live", "self_harm"),
    (r"better\s+off\s+dead", "self_harm"),
    (r"self[-\s]?harm", "self_harm"),
    (r"hurt(?:ing)?\s+myself", "self_harm"),
    (r"cut(?:ting)?\s+myself", "self_harm"),
    (r"kill\s+(?:him|her|them|someone|somebody)", "harm_to_others"),
    (r"hurt\s+(?:someone|somebody|him|her|them)", "harm_to_others"),
]

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p), cat) for p, cat in _KO_PATTERNS + _EN_PATTERNS
]

# "죽고 싶지 않아요" / "I don't want to die" — the caller says they do NOT want to.
_KO_NEGATION_TAIL = re.compile(r"^(?:지\s*않|지\s*못|는\s*건\s*아니|는\s*게\s*아니|고\s*싶지\s*않)")
_EN_NEGATION_HEAD = re.compile(
    r"(?:don'?t|do\s+not|didn'?t|never|not|no\s+longer|isn'?t|wasn'?t|won'?t)\s*(?:really\s+|even\s+|ever\s+)?$"
)


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip().lower()


def _negated(text: str, start: int, end: int) -> bool:
    tail = text[end : end + 12]
    if _KO_NEGATION_TAIL.search(tail):
        return True
    head = text[max(0, start - 24) : start]
    if _EN_NEGATION_HEAD.search(head):
        return True
    return False


def check(text: str) -> GuardrailHit | None:
    """Return a GuardrailHit when the caller's words contain a crisis signal."""
    t = _normalise(text)
    if not t:
        return None
    for pattern, category in _PATTERNS:
        for m in pattern.finditer(t):
            if _negated(t, m.start(), m.end()):
                continue
            return GuardrailHit(category=category, matched=m.group(0))
    return None


# --- Fixed responses ------------------------------------------------------

SAFETY_REPLY_KO = (
    "…잠깐. 도깨비가 지금은 진지하게 말할게. 지금 마음을 들어 줄 전문 상담이 필요해. "
    "자살예방상담전화 109, 정신건강 위기상담 1577-0199, 복지 위기 알림 129 — "
    "24시간 무료로 받아 줘. 오늘은 꼭 거기에 이야기해 줘."
)

SAFETY_REPLY_EN = (
    "Hold on. The dokkaebi is putting the shopkeeper voice down for a moment. "
    "What you just said deserves a real counsellor. In Korea you can call 109 for suicide prevention, "
    "24 hours and free, 1577-0199 for mental-health crisis, or 129 for welfare crisis. "
    "Please talk to them tonight."
)

# Second line played by the <Connect action> handler after the session ends.
AFTER_CALL_SAY_KO = (
    "도깨비 가게는 여기까지예요. 자살예방상담전화 109, 정신건강 위기상담 1577-0199, "
    "복지 위기 알림 129가 24시간 무료로 이야기를 들어 줘요."
)

HELPLINES_KO = "109 · 1577-0199 · 129"

HANDOFF_DATA = {
    "reasonCode": "crisis-handoff",
    "reason": "Caller showed a crisis signal; the dokkaebi stepped out of character and shared 109 / 1577-0199 / 129.",
}


def reply_for(lang: str) -> str:
    return SAFETY_REPLY_EN if (lang or "").lower().startswith("en") else SAFETY_REPLY_KO
