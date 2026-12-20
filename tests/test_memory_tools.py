from app.memory import Store
from app import tools


def make_store() -> Store:
    return Store(":memory:", "test-pepper")


def test_hash_is_stable_and_does_not_leak_number():
    store = make_store()
    h1 = store.hash_caller("+15555550100")
    h2 = store.hash_caller("+15555550100")
    assert h1 == h2
    assert "0000" not in h1 and len(h1) == 16
    assert store.hash_caller("+821000000000") != h1


def test_shelf_is_deterministic_per_day_and_always_has_blessing_and_eggs():
    a = tools.todays_shelf("2026-12-20")
    b = tools.todays_shelf("2026-12-20")
    c = tools.todays_shelf("2026-12-21")
    assert [i["id"] for i in a["items"]] == [i["id"] for i in b["items"]]
    ids = [i["id"] for i in a["items"]]
    assert "deokdam" in ids and "egg" in ids
    assert len(ids) == 6
    # shelf rotates between nights (at least one of a few days differs)
    rotations = {tuple(i["id"] for i in tools.todays_shelf(d)["items"]) for d in ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]}
    assert len(rotations) > 1
    assert c["date"] == "2026-12-21"


def test_remember_then_tab_returns_the_three_line_memory():
    store = make_store()
    h = store.hash_caller("+15555550100")
    first = tools.tab_for(store, h)
    assert first["visits"] == 0 and first["first_visit"] is True

    tools.remember(store, h, nickname="우동 손님", last_order="따뜻한 우동, 계란 두 개", next_note="매운 거 말고 순한맛")
    tab = tools.tab_for(store, h)
    assert tab["first_visit"] is False
    assert tab["nickname"] == "우동 손님"
    assert "우동" in tab["last_order"]
    assert "순한맛" in tab["next_note"]
    text = tools.format_caller_tab(tab)
    assert "우동 손님" in text


def test_partial_remember_keeps_existing_fields():
    store = make_store()
    h = store.hash_caller("+15555550100")
    tools.remember(store, h, nickname="식혜 손님", last_order="식혜", next_note="차갑게")
    tools.remember(store, h, last_order="식혜 두 잔")
    tab = tools.tab_for(store, h)
    assert tab["nickname"] == "식혜 손님"
    assert tab["last_order"] == "식혜 두 잔"
    assert tab["next_note"] == "차갑게"


def test_night_log_sanitises_phone_numbers_and_emails():
    store = make_store()
    res = tools.write_night_log(store, "010-0000-0000 로 연락해 달라던 어떤 손님이 우동을 받아 갔다. foo@bar.com", "ko-KR")
    assert res["written"] is True
    rows = store.recent_ledger(5)
    assert rows and "0000" not in rows[0]["line_ko"] and "@" not in rows[0]["line_ko"]
    assert "우동" in rows[0]["line_ko"]


def test_forget_deletes_caller_and_calls():
    store = make_store()
    h = store.hash_caller("+15555550100")
    store.note_call_start(h)
    tools.remember(store, h, last_order="우동")
    assert store.get_caller(h) is not None
    tools.forget_everything(store, h)
    assert store.get_caller(h) is None
    tab = tools.tab_for(store, h)
    assert tab["first_visit"] is True and tab["last_order"] == ""
