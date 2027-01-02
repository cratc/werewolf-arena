"""九人标准局。视角隔离与事件台账借鉴 yetote/RoundTable-AI（Apache-2.0）。
原项目版权归 yetote 及其贡献者所有；此处为独立 Python 实现。
"""

from collections import Counter
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random
from typing import TypeVar, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from .decision import Decision, DecisionRequest, PlayerView, VisibleEvent
from .events import (
    Announcement, Audience, DecisionRecord, EventPayload, GameCreated, GameEnded, GameEvent, Inspection,
    PhaseChanged, PlayerAction, PlayerDied, Result, RoleAssigned, SkillUsed, Speech,
    SpeechOrder, VoteCast, VoteResult, WitchNotified,
)
from .types import STANDARD_9, BoardConfig, Phase, Role

Choices = tuple[PlayerAction, ...]
Action = TypeVar("Action", bound=PlayerAction)
Turns = Generator[Choices, PlayerAction, None]


@dataclass(frozen=True)
class GodView:
    roles: dict[int, Role]
    alive: tuple[int, ...]
    events: tuple[GameEvent, ...]
    result: Result | None


def winner(roles: set[Role], board: BoardConfig) -> Result | None:
    wolves_dead = Role.WEREWOLF not in roles
    villagers_dead = Role.VILLAGER not in roles
    gods_dead = roles.isdisjoint({Role.SEER, Role.WITCH, Role.HUNTER})
    good_lost = villagers_dead or gods_dead
    if board.win_condition == "eliminate_all":
        good_lost = villagers_dead and gods_dead
    if wolves_dead:
        return board.simultaneous_win if good_lost else "good"
    return "wolves" if good_lost else None


class GameEngine:
    def __init__(
        self, board: BoardConfig = STANDARD_9, *, seed: int | None = None, game_id: UUID | None = None,
        fixed_roles: dict[int, Role] | None = None,
    ):
        if board.roles != STANDARD_9.roles or board.sheriff_election:
            raise ValueError("仅支持无警长的九人标准局")
        self._board = board.model_copy(deep=True)
        if fixed_roles is None:
            deck = list(Counter(board.roles).elements())
            Random(seed).shuffle(deck)
        else:
            seats = range(1, sum(board.roles.values()) + 1)
            if fixed_roles.keys() != set(seats) or Counter(fixed_roles.values()) != board.roles:
                raise ValueError("固定发牌的座位或角色数量与板子不符")
            deck = [fixed_roles[seat] for seat in seats]
        self.game_id = game_id or (uuid4() if seed is None else uuid5(NAMESPACE_URL, f"arena:{seed}"))
        self._logical_clock = seed is not None
        self.phase = Phase.WAITING
        self.round_no = 0
        self.result: Result | None = None
        self._roles: dict[int, Role] = {}
        self._alive: set[int] = set()
        self._heal = self._poison = True
        self._events: list[GameEvent] = []
        self._turns = self._play(deck)
        self._choices: Choices = ()
        self._emit(GameCreated(board=self._board), "public")

    @property
    def board(self) -> BoardConfig:
        return self._board.model_copy(deep=True)

    @property
    def alive(self) -> tuple[int, ...]:
        return tuple(sorted(self._alive))

    def _seats(self, role: Role) -> tuple[int, ...]:
        return tuple(seat for seat, card in self._roles.items() if card == role)

    def god_view(self) -> GodView:
        events = tuple(event.model_copy(deep=True) for event in self._events)
        return GodView(self._roles.copy(), self.alive, events, self.result)

    def player_view(self, player_id: int) -> PlayerView:
        if player_id not in self._roles:
            raise ValueError("未知座位")
        role = self._roles[player_id]
        teammates = ()
        if role == Role.WEREWOLF:
            teammates = tuple(seat for seat in self._seats(role) if seat != player_id)
        events = tuple(
            VisibleEvent(event.round_no, event.phase, event.payload.model_copy(deep=True))
            for event in self._events
            if event.audience == "public"
            or (isinstance(event.audience, tuple) and player_id in event.audience)
        )
        return PlayerView(player_id, role, teammates, self.alive, events)

    @property
    def request(self) -> DecisionRequest | None:
        if not self._choices:
            return None
        choices = tuple(action.model_copy() for action in self._choices)
        return DecisionRequest(self.round_no, self.phase, self.player_view(choices[0].seat), choices)

    def _emit(self, payload: EventPayload, audience: Audience = "referee") -> None:
        offset = len(self._events)
        created_at = (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=offset)
                      if self._logical_clock else datetime.now(UTC))
        self._events.append(GameEvent(
            game_id=self.game_id, seq=offset + 1, round_no=self.round_no, phase=self.phase,
            created_at=created_at, audience=audience, payload=payload,
        ))

    def _phase(self, phase: Phase) -> None:
        self.phase = phase
        self._emit(PhaseChanged(next_phase=phase), "referee" if phase == Phase.DEATH_SKILL else "public")

    def record_decision(self, record: DecisionRecord) -> GameEvent:
        """仅裁判可见；回放前缀也可以停在行动前的决策记录。"""
        if not self._choices or record.seat != self._choices[0].seat:
            raise ValueError("决策座位不符")
        if isinstance(self._events[-1].payload, DecisionRecord):
            raise ValueError("重复决策记录")
        self._emit(record.model_copy(deep=True))
        return self._events[-1].model_copy(deep=True)

    def advance(self, action: PlayerAction | None = None) -> tuple[GameEvent, ...]:
        """首次无参发牌，此后提交一次选择，推进到下一决策点或终局。"""
        if self.result is not None:
            raise ValueError("对局已结束")
        start = len(self._events)
        if self.phase == Phase.WAITING:
            if action is not None:
                raise ValueError("请先发牌")
            self._choices = next(self._turns)
        else:
            record = action.decision if isinstance(action, PlayerAction) else None
            if record is not None:
                action = action.model_copy(update={"decision": None})
            if isinstance(action, Speech) and self.phase == Phase.DAY_SPEECH:
                if action.seat != self._choices[0].seat or not isinstance(action.text, str):
                    raise ValueError("非法发言")
                action = Speech(seat=action.seat, text=action.text)
            else:
                try:
                    action = self._choices[self._choices.index(action)]
                except ValueError:
                    raise ValueError(f"{self.phase}: 非法行动 {action}") from None
            if record is not None:
                self.record_decision(record)
            try:
                self._choices = self._turns.send(action)
            except StopIteration:
                self._choices = ()
        return tuple(event.model_copy(deep=True) for event in self._events[start:])

    def run(self, decision: Decision, *, max_rounds: int = 100) -> Result:
        if self.phase == Phase.WAITING:
            self.advance()
        while self.result is None:
            if self.round_no > max_rounds:
                raise RuntimeError(f"超过 {max_rounds} 轮，未分胜负")
            request = self.request
            if request is None:
                raise RuntimeError("缺少决策请求")
            self.advance(decision.choose(request))
        return self.result

    def _ask(self, choices: tuple[Action, ...], audience: Audience) -> Generator[Choices, PlayerAction, Action]:
        action = cast(Action, (yield choices))
        self._emit(action, audience)
        return action

    def _play(self, deck: list[Role]) -> Turns:
        self._phase(Phase.DEAL)
        self._roles = dict(enumerate(deck, 1))
        self._alive = set(self._roles)
        for seat, role in self._roles.items():
            self._emit(RoleAssigned(seat=seat, role=role), (seat,))
        while self.result is None:
            self.round_no += 1
            yield from self._night()
            if self.result is None:
                yield from self._day()
        self._phase(Phase.FINISHED)
        self._emit(GameEnded(result=self.result), "public")

    def _night(self) -> Turns:
        self._phase(Phase.NIGHT_WOLVES)
        wolves = tuple(seat for seat in self.alive if self._roles[seat] == Role.WEREWOLF)
        attacks = tuple(SkillUsed(seat=wolves[0], skill="attack", target=target)
                        for target in (*self.alive, None))
        attack = yield from self._ask(attacks, wolves)
        victim = attack.target
        poisoned = None

        self._phase(Phase.NIGHT_WITCH)
        witch, = self._seats(Role.WITCH)
        if witch in self._alive and (self._heal or self._poison):
            options = [SkillUsed(seat=witch, skill="pass", target=None)]
            if self._heal:
                self._emit(WitchNotified(target=victim), (witch,))
                policy = self._board.witch_self_save
                self_save = policy == "always" or (policy == "first_night" and self.round_no == 1)
                if victim is not None and (victim != witch or self_save):
                    options.append(SkillUsed(seat=witch, skill="heal", target=victim))
            if self._poison:
                options.extend(SkillUsed(seat=witch, skill="poison", target=seat)
                               for seat in self.alive if seat != witch)
            potion = yield from self._ask(tuple(options), (witch,))
            if potion.skill == "heal":
                self._heal = False
                victim = None
            elif potion.skill == "poison":
                self._poison = False
                poisoned = potion.target

        self._phase(Phase.NIGHT_SEER)
        seer, = self._seats(Role.SEER)
        if seer in self._alive:
            checks = tuple(SkillUsed(seat=seer, skill="inspect", target=seat)
                           for seat in self.alive if seat != seer)
            check = yield from self._ask(checks, (seer,))
            target = cast(int, check.target)
            team = "wolves" if self._roles[target] == Role.WEREWOLF else "good"
            self._emit(Inspection(target=target, team=team), (seer,))

        self._phase(Phase.NIGHT_SETTLEMENT)
        deaths = tuple(seat for seat in self.alive if seat in (victim, poisoned))
        for seat in deaths:
            causes = tuple(cause for cause, target in (("attack", victim), ("poison", poisoned))
                           if seat == target)
            self._die(PlayerDied(seat=seat, causes=causes))
        self._phase(Phase.DAY_ANNOUNCEMENT)
        self._emit(Announcement(deaths=deaths, peaceful=not deaths), "public")
        yield from self._settle(victim if victim != poisoned else None)

    def _day(self) -> Turns:
        self._phase(Phase.DAY_SPEECH)
        self._emit(SpeechOrder(seats=self.alive), "public")
        for seat in self.alive:
            yield from self._ask((Speech(seat=seat),), "public")

        self._phase(Phase.DAY_VOTE)
        ballots = []
        for seat in self.alive:
            choices = tuple(VoteCast(seat=seat, target=target)
                            for target in (*self.alive, None) if target != seat)
            vote = yield from self._ask(choices, (seat,))
            ballots.append(vote)
        counts = Counter(vote.target for vote in ballots if vote.target is not None)
        leaders = counts.most_common(2)
        exiled = None
        if leaders and (len(leaders) == 1 or leaders[0][1] > leaders[1][1]):
            exiled = leaders[0][0]
        self._phase(Phase.DAY_SETTLEMENT)
        self._emit(VoteResult(ballots=tuple(ballots), exiled=exiled), "public")
        if exiled is not None:
            self._die(PlayerDied(seat=exiled, causes=("exile",)), "public")
        yield from self._settle(exiled)

    def _die(self, death: PlayerDied, audience: Audience = "referee") -> None:
        self._alive.remove(death.seat)
        self._emit(death, audience)

    def _settle(self, gun_candidate: int | None) -> Turns:
        if gun_candidate is not None and self._roles[gun_candidate] == Role.HUNTER:
            self._phase(Phase.DEATH_SKILL)
            shots = tuple(SkillUsed(seat=gun_candidate, skill="shoot", target=target)
                          for target in (*self.alive, None))
            shot = cast(SkillUsed, (yield shots))
            if shot.target is None:
                self._emit(shot, (gun_candidate,))
            else:
                self._emit(shot, "public")
                self._die(PlayerDied(seat=shot.target, causes=("shot",)), "public")
        self._phase(Phase.SETTLEMENT)
        self.result = winner({self._roles[seat] for seat in self._alive}, self._board)
