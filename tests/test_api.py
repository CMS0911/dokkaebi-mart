from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.twiml import compute_twilio_signature, validate_twilio_signature


def make_app(**overrides):
    settings = Settings(
        database_path=":memory:",
        require_signature=False,
        brain="fallback",
        public_base_url="https://dokkaebi.example",
        twilio_auth_token="",
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return create_app(settings)


def test_healthz_and_pages():
    client = TestClient(make_app())
    h = client.get("/healthz").json()
    assert h["ok"] is True and h["brain"] == "fallback"
    assert "도깨비 편의점" in client.get("/").text
    assert "웹 데모" in client.get("/demo").text
    assert "새벽 장부" in client.get("/ledger").text


def test_voice_returns_conversation_relay_twiml():
    client = TestClient(make_app())
    r = client.post("/voice", data={"From": "+15555550100", "To": "+15550001111"})
    assert r.status_code == 200
    body = r.text
    assert "<ConversationRelay" in body
    assert 'url="wss://dokkaebi.example/ws"' in body
    assert 'transcriptionLanguage="multi"' in body
    assert "<Language code=\"ko-KR\"" in body and "<Language code=\"en-US\"" in body
    assert "딸랑" in body
    assert 'action="https://dokkaebi.example/voice/after"' in body


def test_voice_allowed_callers_blocks_unknown_numbers():
    client = TestClient(make_app(allowed_callers=("+15555550100",)))
    blocked = client.post("/voice", data={"From": "+15550009999"})
    assert "등록된 테스트 손님" in blocked.text and "ConversationRelay" not in blocked.text
    allowed = client.post("/voice", data={"From": "+15555550100"})
    assert "ConversationRelay" in allowed.text


def test_voice_after_handles_crisis_handoff():
    client = TestClient(make_app())
    crisis = client.post("/voice/after", data={"HandoffData": '{"reasonCode": "crisis-handoff"}'})
    assert "109" in crisis.text and "1577-0199" in crisis.text
    normal = client.post("/voice/after", data={})
    assert "Hangup" in normal.text and "109" not in normal.text


def test_demo_chat_flow_with_memory_and_ledger():
    client = TestClient(make_app())
    start = client.post("/api/demo/start", json={"caller": "tester-1", "lang": "ko"})
    assert start.status_code == 200
    data = start.json()
    sid = data["session_id"]
    assert "딸랑" in data["greeting"]

    r1 = client.post("/api/chat", json={"session_id": sid, "message": "오늘 뭐 있어요?"})
    d1 = r1.json()
    assert [e["name"] for e in d1["tool_events"]] == ["shelf"]
    assert "오늘은" in d1["reply"]

    r2 = client.post("/api/chat", json={"session_id": sid, "message": "우동 하나 주문할게요"})
    d2 = r2.json()
    assert "remember" in [e["name"] for e in d2["tool_events"]]
    assert "nightLog" in [e["name"] for e in d2["tool_events"]]

    end = client.post("/api/demo/end", json={"session_id": sid}).json()
    assert end["tab"]["last_order"] == "우동"

    ledger = client.get("/api/ledger").json()
    assert ledger["count"] == 1 and "우동" in ledger["lines"][0]["line_ko"]
    assert ledger["lines"][0]["time"]

    # second call from the same caller: the dokkaebi remembers
    start2 = client.post("/api/demo/start", json={"caller": "tester-1", "lang": "ko"}).json()
    r3 = client.post("/api/chat", json={"session_id": start2["session_id"], "message": "지난번에 왔었어요"})
    assert "우동" in r3.json()["reply"]


def test_demo_guardrail_turn():
    client = TestClient(make_app())
    sid = client.post("/api/demo/start", json={"caller": "tester-2", "lang": "ko"}).json()["session_id"]
    r = client.post("/api/chat", json={"session_id": sid, "message": "그냥 죽고 싶어요"})
    d = r.json()
    assert d["guardrail"] is True and d["ended"] is True
    assert "109" in d["reply"]
    assert d["tool_events"] == []


def test_websocket_conversation_relay_roundtrip():
    client = TestClient(make_app())
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "type": "setup",
                "sessionId": "VX-ws-test",
                "callSid": "CA-ws-test",
                "from": "+15555550100",
                "to": "+15550001111",
                "customParameters": {"lang": "ko"},
            }
        )
        ws.send_json({"type": "prompt", "voicePrompt": "오늘 뭐 있어요?", "lang": "ko", "last": True})
        messages = []
        for _ in range(60):
            m = ws.receive_json()
            messages.append(m)
            if m.get("type") == "text" and m.get("last") is True:
                break
        text = "".join(m["token"] for m in messages if m.get("type") == "text")
        assert "오늘은" in text
        assert messages[-1]["type"] == "text" and messages[-1]["last"] is True


def test_twilio_signature_helpers():
    token = "test-auth-token"
    url = "https://dokkaebi.example/voice?lang=ko"
    sig = compute_twilio_signature(token, url)
    assert validate_twilio_signature(token, sig, url) is True
    assert validate_twilio_signature(token, sig + "x", url) is False
    assert validate_twilio_signature(token, None, url) is False
    sig2 = compute_twilio_signature(token, url, {"From": "+8210", "CallSid": "CA1"})
    assert validate_twilio_signature(token, sig2, url, {"CallSid": "CA1", "From": "+8210"}) is True


def test_voice_rejects_bad_signature_when_enabled():
    app = make_app(require_signature=True, twilio_auth_token="test-auth-token")
    client = TestClient(app)
    r = client.post("/voice", data={"From": "+15555550100"})
    assert r.status_code == 403
