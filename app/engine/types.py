from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, PositiveInt


class Phase(StrEnum):
    WAITING = "waiting"
    DEAL = "deal"
    NIGHT_GUARD = "night_guard"
    NIGHT_WOLVES = "night_wolves"
    NIGHT_WITCH = "night_witch"
    NIGHT_SEER = "night_seer"
    NIGHT_SETTLEMENT = "night_settlement"
    SHERIFF_ELECTION = "sheriff_election"
    SHERIFF_VOTE = "sheriff_vote"
    DAY_ANNOUNCEMENT = "day_announcement"
    LAST_WORDS = "last_words"
    DAY_SPEECH = "day_speech"
    DAY_VOTE = "day_vote"
    PK_SPEECH = "pk_speech"
    PK_VOTE = "pk_vote"
    DEATH_SKILL = "death_skill"
    DAY_SETTLEMENT = "day_settlement"
    SETTLEMENT = "settlement"
    FINISHED = "finished"


class Role(StrEnum):
    WEREWOLF = "werewolf"
    WOLF_KING = "wolf_king"
    VILLAGER = "villager"
    SEER = "seer"
    WITCH = "witch"
    HUNTER = "hunter"
    GUARD = "guard"
    IDIOT = "idiot"
    KNIGHT = "knight"


class BoardConfig(BaseModel):
    code: str
    roles: dict[Role, PositiveInt] = Field(min_length=1)
    sheriff_election: bool = False
    win_condition: Literal["eliminate_side", "eliminate_all"] = "eliminate_side"
    simultaneous_win: Literal["draw", "good", "wolves"] = "draw"
    witch_self_save: Literal["first_night", "never", "always"] = "first_night"
    guard_and_save_kills: bool = True
    wolf_king_duel_shot: bool = False  # 第四阶段实现骑士与狼王时，控制决斗出局的狼王能否开枪。


STANDARD_9 = BoardConfig(
    code="standard_9",
    roles={Role.WEREWOLF: 3, Role.VILLAGER: 3, Role.SEER: 1, Role.WITCH: 1, Role.HUNTER: 1},
)
