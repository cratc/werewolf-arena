"""用原局发牌和玩家行动重跑引擎，逐事件验证完整日志或任意非空前缀。"""

from collections import Counter, deque
from collections.abc import Iterable

from .events import DecisionRecord, GameCreated, GameEnded, GameEvent, PlayerAction, PlayerDied, RoleAssigned
from .game import GameEngine, GodView
from .types import Phase, Role


def _replay_engine(events: tuple[GameEvent, ...]) -> GameEngine:
    first = events[0]
    if not isinstance(first.payload, GameCreated):
        raise ValueError("seq=1: 首事件必须是 GameCreated")
    board = first.payload.board
    remaining = Counter(board.roles)
    roles: dict[int, Role] = {}
    for seq, event in enumerate(events, 1):
        if event.seq != seq:
            raise ValueError(f"seq={seq}: 事件序号不连续，实际为 seq={event.seq}")
        card = event.payload
        if isinstance(card, RoleAssigned):
            if card.seat != len(roles) + 1 or remaining[card.role] <= 0:
                raise ValueError(f"seq={seq}: 发牌座位或角色数量错误")
            roles[card.seat] = card.role
            remaining[card.role] -= 1

    for role in remaining.elements():
        roles[len(roles) + 1] = role
    try:
        return GameEngine(board, game_id=first.game_id, fixed_roles=roles)
    except ValueError as error:
        raise ValueError(f"seq=1: {error}") from error


def replay(events: Iterable[GameEvent]) -> GodView:
    """保留原时间戳；前缀可停在发牌或一次 advance 产生的结算事件中间。"""
    log = tuple(events)
    if not log:
        raise ValueError("事件日志为空")
    engine = _replay_engine(log)
    pending = deque(engine.god_view().events)
    verified = []
    roles = {}
    dead = set()
    result = None
    for event in log:
        if not pending:
            if engine.phase == Phase.WAITING:
                pending.extend(engine.advance())
            elif isinstance(event.payload, (DecisionRecord, PlayerAction)):
                try:
                    if isinstance(event.payload, DecisionRecord):
                        pending.append(engine.record_decision(event.payload))
                    else:
                        pending.extend(engine.advance(event.payload))
                except ValueError as error:
                    raise ValueError(f"seq={event.seq}: {error}") from error
            else:
                raise ValueError(f"seq={event.seq}: 未预期的事件 {event.payload.type}")

        actual = pending.popleft()
        for field in ("seq", "round_no", "phase", "audience", "payload"):
            if getattr(actual, field) != getattr(event, field):
                raise ValueError(f"seq={event.seq}: {field} 与重演结果不符")
        actual.created_at = event.created_at
        verified.append(actual)

        payload = actual.payload
        if isinstance(payload, RoleAssigned):
            roles[payload.seat] = payload.role
        elif isinstance(payload, PlayerDied):
            dead.add(payload.seat)
        elif isinstance(payload, GameEnded):
            result = payload.result

    alive = tuple(seat for seat in roles if seat not in dead)
    return GodView(roles, alive, tuple(verified), result)
