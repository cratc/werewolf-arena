from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, NonNegativeInt, PositiveInt

from .types import BoardConfig, Phase, Role


class EventType(StrEnum):
    GAME_CREATED = "game_created"
    PHASE_CHANGED = "phase_changed"
    ROLE_ASSIGNED = "role_assigned"
    DECISION = "decision"
    SKILL_USED = "skill_used"
    WITCH_NOTIFIED = "witch_notified"
    INSPECTION = "inspection"
    ANNOUNCEMENT = "announcement"
    SPEECH_ORDER = "speech_order"
    SPEECH = "speech"
    VOTE_CAST = "vote_cast"
    VOTE_RESULT = "vote_result"
    PLAYER_DIED = "player_died"
    GAME_ENDED = "game_ended"


class GameCreated(BaseModel):
    type: Literal[EventType.GAME_CREATED] = EventType.GAME_CREATED
    board: BoardConfig


class PhaseChanged(BaseModel):
    type: Literal[EventType.PHASE_CHANGED] = EventType.PHASE_CHANGED
    next_phase: Phase


class RoleAssigned(BaseModel):
    type: Literal[EventType.ROLE_ASSIGNED] = EventType.ROLE_ASSIGNED
    seat: PositiveInt
    role: Role


FallbackReason = Literal["unbound", "timeout", "http_error", "invalid_output", "game_timeout", "round_limit"]


class DecisionRecord(BaseModel):
    type: Literal[EventType.DECISION] = EventType.DECISION
    seat: PositiveInt
    source: Literal["model", "random", "template"] = "model"
    reasoning: str | None = None
    fallback: bool = False
    reason: FallbackReason | None = None


class ActionBase(BaseModel):
    seat: PositiveInt
    decision: DecisionRecord | None = Field(default=None, exclude=True, repr=False)


class SkillUsed(ActionBase):
    type: Literal[EventType.SKILL_USED] = EventType.SKILL_USED
    skill: Literal["guard", "attack", "heal", "poison", "inspect", "shoot", "duel", "pass"]
    target: PositiveInt | None


class WitchNotified(BaseModel):
    type: Literal[EventType.WITCH_NOTIFIED] = EventType.WITCH_NOTIFIED
    target: PositiveInt | None


class Inspection(BaseModel):
    type: Literal[EventType.INSPECTION] = EventType.INSPECTION
    target: PositiveInt
    team: Literal["good", "wolves"]


class Announcement(BaseModel):
    type: Literal[EventType.ANNOUNCEMENT] = EventType.ANNOUNCEMENT
    deaths: tuple[PositiveInt, ...]
    peaceful: bool


class SpeechOrder(BaseModel):
    type: Literal[EventType.SPEECH_ORDER] = EventType.SPEECH_ORDER
    seats: tuple[PositiveInt, ...]


class Speech(ActionBase):
    type: Literal[EventType.SPEECH] = EventType.SPEECH
    text: str = ""


class VoteCast(ActionBase):
    type: Literal[EventType.VOTE_CAST] = EventType.VOTE_CAST
    target: PositiveInt | None


class VoteResult(BaseModel):
    type: Literal[EventType.VOTE_RESULT] = EventType.VOTE_RESULT
    ballots: tuple[VoteCast, ...]
    exiled: PositiveInt | None


class PlayerDied(BaseModel):
    type: Literal[EventType.PLAYER_DIED] = EventType.PLAYER_DIED
    seat: PositiveInt
    causes: tuple[Literal["attack", "poison", "exile", "shot", "duel"], ...] = Field(min_length=1)


Result = Literal["good", "wolves", "draw"]
Audience = Literal["referee", "public"] | tuple[PositiveInt, ...]


class GameEnded(BaseModel):
    type: Literal[EventType.GAME_ENDED] = EventType.GAME_ENDED
    result: Result


PlayerAction = SkillUsed | Speech | VoteCast
EventPayload = (
    GameCreated | PhaseChanged | RoleAssigned | DecisionRecord | PlayerAction | WitchNotified | Inspection
    | Announcement | SpeechOrder | VoteResult | PlayerDied | GameEnded
)


class GameEvent(BaseModel):
    """按局内序号排序；默认仅裁判可见，也可公开或指定接收座位。"""

    game_id: UUID
    seq: PositiveInt
    round_no: NonNegativeInt
    phase: Phase
    created_at: AwareDatetime
    audience: Audience = "referee"
    payload: EventPayload = Field(discriminator="type")
