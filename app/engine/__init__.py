from typing import Protocol

from .events import GameEvent, PlayerAction
from .types import Phase


class RuleEngine(Protocol):
    """规则引擎的接口约定，不依赖 AI、数据库或 Web 服务。"""

    @property
    def phase(self) -> Phase: ...

    def advance(self, action: PlayerAction | None = None) -> tuple[GameEvent, ...]: ...
