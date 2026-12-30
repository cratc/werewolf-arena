"""视角隔离与跨回合台账借鉴 yetote/RoundTable-AI（Apache-2.0）。
原项目版权归 yetote 及其贡献者所有；此处为独立 Python 实现。
"""

from dataclasses import dataclass
from random import Random
from typing import Protocol

from .events import EventPayload, Inspection, PlayerAction
from .types import Phase, Role


@dataclass(frozen=True)
class VisibleEvent:
    round_no: int
    phase: Phase
    payload: EventPayload


@dataclass(frozen=True)
class PlayerView:
    seat: int
    role: Role
    teammates: tuple[int, ...]
    alive: tuple[int, ...]
    events: tuple[VisibleEvent, ...]

    @property
    def inspections(self) -> tuple[Inspection, ...]:
        return tuple(event.payload for event in self.events if isinstance(event.payload, Inspection))


@dataclass(frozen=True)
class DecisionRequest:
    round_no: int
    phase: Phase
    view: PlayerView
    choices: tuple[PlayerAction, ...]


class Decision(Protocol):
    def choose(self, request: DecisionRequest) -> PlayerAction: ...


class RandomDecision:
    def __init__(self, seed: int | None = None):
        self._random = Random(seed)

    def choose(self, request: DecisionRequest) -> PlayerAction:
        return self._random.choice(request.choices)
