"""Tools the dokkaebi can call: shelf, tab, remember, nightLog, forget."""

from __future__ import annotations

import random
import re
from typing import Any

from .memory import Store, now_kst

# ---------------------------------------------------------------------------
# Today's shelf — deterministic per KST date so the shop keeps one menu a night
# ---------------------------------------------------------------------------

SHELF_BANK: list[dict[str, str]] = [
    {
        "id": "udon",
        "ko": "따뜻한 우동",
        "en": "warm udon",
        "note_ko": "국물이 길어요. 천천히 드세요.",
        "note_en": "The broth takes its time. So can you.",
    },
    {
        "id": "sikhye",
        "ko": "식혜",
        "en": "sweet rice punch",
        "note_ko": "차갑게 드리면 속이 편해요.",
        "note_en": "Served cold, it settles the stomach.",
    },
    {
        "id": "danpatjuk",
        "ko": "단팥죽",
        "en": "sweet red-bean porridge",
        "note_ko": "달아요. 오늘은 조금 더 달게.",
        "note_en": "Sweet. A little extra sweet tonight.",
    },
    {
        "id": "hotteok",
        "ko": "호떡",
        "en": "hotteok",
        "note_ko": "뜨거우니 불고 드세요.",
        "note_en": "Hot — blow on it first.",
    },
    {
        "id": "eomuk",
        "ko": "어묵 국물",
        "en": "fish-cake broth",
        "note_ko": "한 컵 더 드려도 돼요.",
        "note_en": "A second cup is on the house.",
    },
    {
        "id": "banana_milk",
        "ko": "바나나우유",
        "en": "banana milk",
        "note_ko": "편의점의 클래식이죠.",
        "note_en": "The convenience-store classic.",
    },
    {
        "id": "misutgaru",
        "ko": "미숫가루",
        "en": "roasted grain drink",
        "note_ko": "고소해서 잠이 살살 와요.",
        "note_en": "Nutty enough to make sleep sneak up on you.",
    },
    {
        "id": "jujube_tea",
        "ko": "대추차",
        "en": "jujube tea",
        "note_ko": "손이 따뜻해지면 마음도 따라와요.",
        "note_en": "Warm hands, warmer heart.",
    },
    {
        "id": "ginger_tea",
        "ko": "생강차",
        "en": "ginger tea",
        "note_ko": "몸이 가벼워지는 차예요.",
        "note_en": "The tea that lightens your shoulders.",
    },
    {
        "id": "mild_ramen",
        "ko": "순한맛 컵라면",
        "en": "mild cup noodles",
        "note_ko": "매운 거 말고요, 알죠.",
        "note_en": "Not spicy — I remember.",
    },
    {
        "id": "onigiri",
        "ko": "참치마요 주먹밥",
        "en": "tuna-mayo rice ball",
        "note_ko": "손에 쥐면 마음이 놓이죠.",
        "note_en": "Something to hold, something to eat.",
    },
    {
        "id": "corn_soup",
        "ko": "옥수수 수프",
        "en": "corn soup",
        "note_ko": "숟가락이 저절로 나가요.",
        "note_en": "One spoon leads to another.",
    },
]

# Always on the shelf — the "잔소리 없는 덕담"
BLESSING = {
    "id": "deokdam",
    "ko": "잔소리 없는 덕담 하나 (서비스)",
    "en": "one gentle word, no nagging (on the house)",
    "note_ko": "오늘 하루도 버텨서 여기까지 왔으니, 그걸로 충분해요.",
    "note_en": "You made it through the day and all the way here. That is enough for tonight.",
}

SERVICE_EGG = {
    "id": "egg",
    "ko": "계란 두 개 (서비스)",
    "en": "two eggs (on the house)",
    "note_ko": "우동에 넣어 드릴게요.",
    "note_en": "Drop them in the udon.",
}


def todays_shelf(date_str: str | None = None) -> dict[str, Any]:
    """The shelf for a given date (YYYY-MM-DD, KST by default)."""
    d = date_str or now_kst().strftime("%Y-%m-%d")
    rng = random.Random(f"dokkaebi-{d}")
    picks = rng.sample(SHELF_BANK, 4)
    items = picks + [SERVICE_EGG, BLESSING]
    return {"date": d, "items": items}


# ---------------------------------------------------------------------------
# Tab / memory / ledger helpers
# ---------------------------------------------------------------------------

def tab_for(store: Store, caller_hash: str) -> dict[str, Any]:
    """The caller's tab: what the dokkaebi remembers from last time."""
    profile = store.get_caller(caller_hash) or {}
    visits = int(profile.get("call_count") or 0)
    return {
        "visits": visits,
        "first_visit": visits <= 1 and not profile.get("last_order"),
        "nickname": profile.get("nickname", ""),
        "last_order": profile.get("last_order", ""),
        "next_note": profile.get("next_note", ""),
        "last_seen": profile.get("last_seen", ""),
    }


def remember(
    store: Store,
    caller_hash: str,
    *,
    nickname: str = "",
    last_order: str = "",
    next_note: str = "",
) -> dict[str, Any]:
    row = store.save_memory(
        caller_hash, nickname=nickname, last_order=last_order, next_note=next_note
    )
    return {
        "saved": True,
        "nickname": row.get("nickname", ""),
        "last_order": row.get("last_order", ""),
        "next_note": row.get("next_note", ""),
    }


def format_caller_tab(tab: dict[str, Any]) -> str:
    if tab.get("first_visit"):
        return "CALLER'S TAB: no entry — this is their first night here."
    bits = [f"visits so far: {tab['visits']}"]
    if tab.get("nickname"):
        bits.append(f"nickname: {tab['nickname']}")
    if tab.get("last_order"):
        bits.append(f"last order: {tab['last_order']}")
    if tab.get("next_note"):
        bits.append(f"note you left for yourself: {tab['next_note']}")
    if tab.get("last_seen"):
        bits.append(f"last seen: {tab['last_seen']}")
    return "CALLER'S TAB (what you wrote last time): " + "; ".join(bits)


_PHONE_RE = re.compile(r"(?:\+?82[-.\s]?)?0?1\d[-.\s]?\d{3,4}[-.\s]?\d{4}|\b\d{2,4}-\d{3,4}-\d{4}\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def sanitise_ledger_line(line: str) -> str:
    """No phone numbers, no e-mails, no newlines — one anonymous receipt line."""
    text = re.sub(r"\s+", " ", line or "").strip()
    text = _PHONE_RE.sub("***", text)
    text = _EMAIL_RE.sub("***", text)
    text = text.strip(" -—")
    return text[:160]


def write_night_log(store: Store, line: str, lang: str = "ko-KR") -> dict[str, Any]:
    clean = sanitise_ledger_line(line)
    if not clean:
        return {"written": False, "reason": "empty line"}
    if (lang or "").lower().startswith("en"):
        rec = store.add_ledger(line_en=clean)
    else:
        rec = store.add_ledger(line_ko=clean)
    return {"written": True, "id": rec["id"], "line": clean}


def forget_everything(store: Store, caller_hash: str) -> dict[str, Any]:
    store.forget_caller(caller_hash)
    return {"forgotten": True}


# ---------------------------------------------------------------------------
# Gemini function declarations (REST Schema, uppercase types)
# ---------------------------------------------------------------------------

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "shelf",
        "description": "Look at tonight's shelf to see which comfort items are in stock.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "tab",
        "description": "Open this caller's tab: nickname, last order and the note from last time.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "remember",
        "description": "Save a three-line memory of this caller for next time.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "nickname": {"type": "STRING", "description": "A nickname for the caller, e.g. '우동 손님'."},
                "last_order": {"type": "STRING", "description": "What they ordered tonight."},
                "next_note": {"type": "STRING", "description": "What to ask or tease about next time."},
            },
            "required": ["last_order"],
        },
    },
    {
        "name": "nightLog",
        "description": "Write one anonymous receipt line for the public Midnight Ledger. No names, no phone numbers.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "line": {"type": "STRING", "description": "e.g. '따뜻한 우동과 덕담을 받아 갔다. 잔소리는 사양했다.'"},
            },
            "required": ["line"],
        },
    },
    {
        "name": "forget",
        "description": "Erase this caller's tab when they ask to be forgotten.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]
