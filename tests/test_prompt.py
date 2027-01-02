from dataclasses import replace

from app.ai.prompt import build_messages
from app.engine.decision import DecisionRequest
from app.engine.events import Speech, VoteCast
from app.engine.game import GameEngine
from app.engine.types import STANDARD_9, Phase, Role


ROLES = {
    1: Role.WEREWOLF, 2: Role.WEREWOLF, 3: Role.WEREWOLF,
    4: Role.VILLAGER, 5: Role.VILLAGER, 6: Role.VILLAGER,
    7: Role.SEER, 8: Role.WITCH, 9: Role.HUNTER,
}


def first_day():
    game = GameEngine(fixed_roles=ROLES)
    game.advance()
    for skill, target in (("attack", 5), ("heal", 5), ("inspect", 2)):
        game.advance(next(action for action in game.request.choices
                          if action.skill == skill and action.target == target))
    return game


def speech_prompt(game, seat):
    request = DecisionRequest(game.round_no, Phase.DAY_SPEECH, game.player_view(seat), (Speech(seat=seat),))
    return "\n".join(message["content"] for message in build_messages(request))


def test_only_wolves_see_teammates_and_shared_attack():
    game = first_day()
    for seat in range(4, 10):
        prompt = speech_prompt(game, seat)
        assert "狼队友" not in prompt
        assert "狼队刀了" not in prompt
    wolf = speech_prompt(game, 2)
    assert "狼队友：1号、3号" in wolf
    assert "狼队刀了5号" in wolf
    assert "伪装好人" in wolf


def test_seer_and_witch_records_are_personal():
    game = first_day()
    for seat in ROLES:
        prompt = speech_prompt(game, seat)
        assert ("查验2号：狼人" in prompt) == (seat == 7)
        assert ("刀口：5号" in prompt) == (seat == 8)
        assert ("对5号使用了解药" in prompt) == (seat == 8)
        assert "昨夜平安夜" in prompt
        assert "50-200" in prompt


def test_death_announcement_does_not_reveal_night_actions():
    game = GameEngine(fixed_roles=ROLES)
    game.advance()
    for skill, target in (("attack", 5), ("poison", 2), ("inspect", 3)):
        game.advance(next(action for action in game.request.choices
                          if action.skill == skill and action.target == target))
    public = speech_prompt(game, 4)
    assert "昨夜死亡：2号、5号" in public
    assert "[私有]" not in public
    assert "对2号使用了毒药" in speech_prompt(game, 8)
    assert "狼队刀了5号" in speech_prompt(game, 3)


def test_history_preserves_speeches_votes_and_rounds():
    game = first_day()
    while game.phase == Phase.DAY_SPEECH:
        seat = game.request.view.seat
        game.advance(Speech(seat=seat, text=f"我是{seat}号，听下来我怀疑6号，想听他解释。"))
    while game.phase == Phase.DAY_VOTE:
        seat = game.request.view.seat
        game.advance(VoteCast(seat=seat, target=6 if seat != 6 else None))
    messages = build_messages(game.request)
    history = messages[-1]["content"]
    assert "第1轮" in history and "第2轮" in history
    assert "我是9号，听下来我怀疑6号，想听他解释。" in history
    assert "9号投6号" in history and "6号弃票" in history and "放逐6号" in history
    assert '"target": 6' not in history
    assert '"type": "attack", "target": null' in history
    assert "省略 speech" in history
    assert build_messages(game.request) == messages


def test_system_uses_rule_snapshot_and_ignores_spurious_teammates():
    board = STANDARD_9.model_copy(update={"win_condition": "eliminate_all", "witch_self_save": "never"})
    game = GameEngine(board, fixed_roles=ROLES)
    game.advance()
    game.advance(game.request.choices[3])
    request = game.request
    messages = build_messages(replace(request, view=replace(request.view, teammates=(1, 2))))
    assert messages[0]["role"] == "system"
    assert "好人全部出局" in messages[0]["content"]
    assert "不可自救" in messages[0]["content"]
    assert "你是8号，身份：女巫" in messages[0]["content"]
    assert "狼队友" not in messages[0]["content"]
    assert "刀口：4号" in messages[1]["content"]
    assert '"type": "heal", "target": 4' in messages[1]["content"]
