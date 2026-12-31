"""按种子连续运行九人标准局，并独立检查事件日志。"""

import argparse
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.engine.decision import RandomDecision
from app.engine.events import (
    Announcement, GameCreated, GameEnded, PhaseChanged, PlayerDied, RoleAssigned,
    SkillUsed, Speech, SpeechOrder, VoteCast, VoteResult,
)
from app.engine.game import GameEngine, GodView, winner
from app.engine.types import STANDARD_9, Phase, Role


def validate(view: GodView) -> None:
    if not view.events or not isinstance(view.events[0].payload, GameCreated):
        raise ValueError("事件 1: 缺少开局事件")
    board = view.events[0].payload.board
    phase = Phase.WAITING
    round_no = 0
    alive = set(range(1, 10))
    assigned = {}
    votes = {}
    speakers = []
    night_deaths = []
    gunner = None
    next_phase = Phase.DEAL
    after_settlement = Phase.DAY_SPEECH

    for seq, event in enumerate(view.events, 1):
        def check(condition: bool, message: str) -> None:
            if not condition:
                raise ValueError(f"事件 {seq} ({event.phase}): {message}")

        payload = event.payload
        check(event.seq == seq, "事件序号不连续")
        if isinstance(payload, PhaseChanged):
            phase = payload.next_phase
            check(phase == next_phase, f"预期阶段 {next_phase}")
            if phase == Phase.NIGHT_WOLVES:
                check(assigned == view.roles and Counter(assigned.values()) == STANDARD_9.roles, "发牌错误")
                round_no += 1
                night_deaths.clear()
                after_settlement = Phase.DAY_SPEECH
            elif phase == Phase.DAY_SPEECH:
                speakers.clear()
            elif phase == Phase.DAY_VOTE:
                check(speakers == sorted(alive), "发言顺序错误")
                votes.clear()
            elif phase == Phase.DAY_SETTLEMENT:
                check(votes.keys() == alive, "有人漏投")
                after_settlement = Phase.NIGHT_WOLVES
            elif phase == Phase.SETTLEMENT:
                check(gunner is None, "遗漏猎人决策")
            result = winner({view.roles[seat] for seat in alive}, board)
            next_phase = {
                Phase.DEAL: Phase.NIGHT_WOLVES,
                Phase.NIGHT_WOLVES: Phase.NIGHT_WITCH,
                Phase.NIGHT_WITCH: Phase.NIGHT_SEER,
                Phase.NIGHT_SEER: Phase.NIGHT_SETTLEMENT,
                Phase.NIGHT_SETTLEMENT: Phase.DAY_ANNOUNCEMENT,
                Phase.DAY_ANNOUNCEMENT: Phase.DEATH_SKILL if gunner else Phase.SETTLEMENT,
                Phase.DAY_SPEECH: Phase.DAY_VOTE,
                Phase.DAY_VOTE: Phase.DAY_SETTLEMENT,
                Phase.DAY_SETTLEMENT: Phase.SETTLEMENT,
                Phase.DEATH_SKILL: Phase.SETTLEMENT,
                Phase.SETTLEMENT: Phase.FINISHED if result else after_settlement,
                Phase.FINISHED: None,
            }[phase]
        check((event.phase, event.round_no) == (phase, round_no), "阶段或轮次不一致")

        if isinstance(payload, RoleAssigned):
            check(phase == Phase.DEAL and payload.seat not in assigned, "重复或错阶段发牌")
            assigned[payload.seat] = payload.role
        elif isinstance(payload, SkillUsed):
            expected = {
                "attack": (Phase.NIGHT_WOLVES, Role.WEREWOLF),
                "heal": (Phase.NIGHT_WITCH, Role.WITCH),
                "poison": (Phase.NIGHT_WITCH, Role.WITCH),
                "pass": (Phase.NIGHT_WITCH, Role.WITCH),
                "inspect": (Phase.NIGHT_SEER, Role.SEER),
                "shoot": (Phase.DEATH_SKILL, Role.HUNTER),
            }
            check(expected.get(payload.skill) == (phase, assigned[payload.seat]), "非法技能")
            check(payload.target is None or payload.target in alive, "技能目标已死")
            if payload.skill == "shoot":
                check(payload.seat == gunner, "无枪权")
                gunner = None
            else:
                check(payload.seat in alive, "死者行动")
        elif isinstance(payload, PlayerDied):
            check(payload.seat in alive, "重复死亡")
            alive.remove(payload.seat)
            if phase == Phase.NIGHT_SETTLEMENT:
                night_deaths.append(payload.seat)
            elif phase == Phase.DAY_SETTLEMENT:
                check(payload.causes == ("exile",), "放逐死因错误")
            else:
                check(phase == Phase.DEATH_SKILL and payload.causes == ("shot",), "死亡阶段错误")
            if assigned[payload.seat] == Role.HUNTER and "poison" not in payload.causes:
                gunner = payload.seat
                if phase == Phase.DAY_SETTLEMENT:
                    next_phase = Phase.DEATH_SKILL
        elif isinstance(payload, Announcement):
            check(phase == Phase.DAY_ANNOUNCEMENT and tuple(night_deaths) == payload.deaths
                  and payload.peaceful == (not night_deaths), "死讯错误")
        elif isinstance(payload, SpeechOrder):
            check(phase == Phase.DAY_SPEECH and payload.seats == tuple(sorted(alive)), "发言名单错误")
        elif isinstance(payload, Speech):
            check(phase == Phase.DAY_SPEECH and payload.seat in alive, "非法发言")
            speakers.append(payload.seat)
        elif isinstance(payload, VoteCast):
            check(phase == Phase.DAY_VOTE and payload.seat in alive and payload.seat not in votes,
                  "非法或重复投票")
            check(payload.target is None or payload.target in alive - {payload.seat}, "非法选票目标")
            votes[payload.seat] = payload.target
        elif isinstance(payload, VoteResult):
            check(tuple(votes.items()) == tuple((vote.seat, vote.target) for vote in payload.ballots),
                  "公开票型与原始选票不符")
            counts = Counter(target for target in votes.values() if target is not None)
            top = [seat for seat in counts if counts[seat] == max(counts.values())]
            check(phase == Phase.DAY_SETTLEMENT and payload.exiled == (top[0] if len(top) == 1 else None),
                  "放逐结果错误")
        elif isinstance(payload, GameEnded):
            check(phase == Phase.FINISHED and seq == len(view.events)
                  and payload.result == result == view.result, "终局结果错误")

    if not isinstance(view.events[-1].payload, GameEnded) or set(view.alive) != alive:
        raise ValueError("未正常结束或存活名单不一致")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--games", type=int, default=20, help="对局数（默认 20）")
    parser.add_argument("--seed", type=int, default=0, help="起始种子，每局递增 1")
    args = parser.parse_args()
    if args.games < 1:
        parser.error("局数必须为正整数")
    totals = Counter()
    for seed in range(args.seed, args.seed + args.games):
        engine = GameEngine(seed=seed)
        try:
            result = engine.run(RandomDecision(seed))
            validate(engine.god_view())
        except Exception as error:
            error.add_note(f"复现：python scripts/autoplay.py -n 1 --seed {seed}")
            raise
        totals[result] += 1
    print(f"{args.games} 局校验通过：好人胜 {totals['good']}，狼人胜 {totals['wolves']}，和局 {totals['draw']}")


if __name__ == "__main__":
    main()
