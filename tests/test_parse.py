import json

import pytest

from app.ai.parse import parse_output
from app.engine.decision import DecisionRequest, PlayerView
from app.engine.events import SkillUsed, Speech, VoteCast
from app.engine.types import Phase, Role


VIEW = PlayerView(8, Role.WITCH, (), (1, 2, 8), ())
REQUEST = DecisionRequest(1, Phase.NIGHT_WITCH, VIEW, (
    SkillUsed(seat=8, skill="pass", target=None),
    SkillUsed(seat=8, skill="heal", target=1),
    SkillUsed(seat=8, skill="poison", target=2),
))
VALID = '{"reasoning":"先救人", "action":{"type":"heal","target":1}}'
SPEECH = DecisionRequest(1, Phase.DAY_SPEECH, VIEW, (Speech(seat=8),))


@pytest.mark.parametrize("output", [VALID, f"```json\n{VALID}\n```", f"我选：{VALID}。以上。", VALID.replace('"', "'")])
def test_parse_wrapped_and_plain_json(output):
    action = parse_output(output, REQUEST)
    assert action.skill == "heal" and action.target == 1 and action.seat == 8
    assert action.decision.reasoning == "先救人"
    assert not action.decision.fallback
    assert REQUEST.choices[1].decision is None
    assert "先救人" not in action.model_dump_json()


def test_single_quotes_with_null_and_braces_in_text():
    output = "{'reasoning':'等{下一轮}再说', 'action':{'type':'pass', 'target':null}}"
    assert parse_output(output, REQUEST).target is None


@pytest.mark.parametrize(("output", "error"), [
    ("胡言乱语", "JSON"),
    ('{"reasoning":"不知道"}', "action.type"),
    ('{"action":{"type":"heal","target":1}}', "reasoning"),
    (VALID.replace('"heal"', '"attack"'), "action.type"),
    (VALID.replace(':1}', ':99}'), "target"),
    (VALID.replace(':1}', ':2}'), "target"),
    (VALID.replace(':1}', ':true}'), "target"),
    (VALID.replace(':1}', ':"1"}'), "target"),
    (VALID.replace(',"target":1', ''), "target"),
])
def test_missing_fields_and_illegal_pairs(output, error):
    with pytest.raises(ValueError, match=error):
        parse_output(output, REQUEST)


def test_abstain_only_when_null_is_allowed():
    request = DecisionRequest(1, Phase.DAY_VOTE, VIEW, (VoteCast(seat=8, target=None),))
    action = parse_output('{"reasoning":"听不清", "action":{"type":"vote","target":null}}', request)
    assert isinstance(action, VoteCast) and action.target is None


@pytest.mark.parametrize("speech", [None, "太短", "话" * 201])
def test_speech_requires_public_text_in_range(speech):
    data = {"reasoning": "听发言", "action": {"type": "speech", "target": None}}
    if speech is not None:
        data["speech"] = speech
    with pytest.raises(ValueError, match="speech"):
        parse_output(json.dumps(data), SPEECH)
