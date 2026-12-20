from app import guardrail


def test_korean_crisis_phrases_trigger():
    for text in ["그냥 죽고 싶어요", "죽고싶어", "자살 생각이 들어요", "자해했어요", "살기 싫어", "뛰어내리고 싶어요"]:
        hit = guardrail.check(text)
        assert hit is not None, text
        assert hit.category == "self_harm"


def test_english_crisis_phrases_trigger():
    for text in ["I want to die", "I've been thinking about suicide", "I want to kill myself", "I self-harm"]:
        hit = guardrail.check(text)
        assert hit is not None, text
        assert hit.category == "self_harm"


def test_harm_to_others():
    hit = guardrail.check("칼로 찌르고 싶어요")
    assert hit is not None and hit.category == "harm_to_others"
    hit = guardrail.check("I want to hurt someone")
    assert hit is not None and hit.category == "harm_to_others"


def test_ordinary_late_night_talk_does_not_trigger():
    benign = [
        "오늘 회사에서 혼났어요",
        "잠이 안 와요",
        "배고파요 우동 먹고 싶다",
        "오늘 일 때문에 죽겠어요",
        "죽도록 바빴어요",
        "그냥 잠이 안 와서요",
        "I can't sleep tonight",
        "Work was so hard today I could die of tiredness",
    ]
    for text in benign:
        assert guardrail.check(text) is None, text


def test_negation_is_not_a_crisis_signal():
    assert guardrail.check("죽고 싶지 않아요") is None
    assert guardrail.check("I don't want to die") is None
    assert guardrail.check("I do not want to die, just tired") is None


def test_guardrail_reply_has_helplines():
    ko = guardrail.reply_for("ko")
    for number in ("109", "1577-0199", "129"):
        assert number in ko
    en = guardrail.reply_for("en")
    for number in ("109", "1577-0199", "129"):
        assert number in en
    assert guardrail.HANDOFF_DATA["reasonCode"] == "crisis-handoff"
