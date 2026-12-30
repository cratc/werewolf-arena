import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from app.db.games import GameStore
from app.engine.decision import RandomDecision
from app.engine.events import (
    Announcement, GameEvent, Inspection, PhaseChanged, PlayerDied, RoleAssigned, SkillUsed, Speech,
    SpeechOrder, VoteCast, VoteResult, WitchNotified,
)
from app.engine.game import GameEngine, winner
from app.engine.types import STANDARD_9, Phase, Role
from scripts.autoplay import validate


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self, **settings):
        board = STANDARD_9.model_copy(update=settings)
        self.game = GameEngine(board, seed=42)
        self.game.advance()
        self.roles = self.game.god_view().roles
        self.wolves = self.seats(Role.WEREWOLF)
        self.villagers = self.seats(Role.VILLAGER)
        self.witch, = self.seats(Role.WITCH)
        self.hunter, = self.seats(Role.HUNTER)
        self.seer, = self.seats(Role.SEER)

    def seats(self, role):
        return [seat for seat, card in self.roles.items() if card == role]

    def payloads(self, kind):
        return [event.payload for event in self.game.god_view().events if isinstance(event.payload, kind)]

    def skill(self, name, target=None):
        seat = self.game.request.view.seat
        self.game.advance(SkillUsed(seat=seat, skill=name, target=target))

    def night(self, victim=None, potion="pass", target=None, inspect=None):
        self.skill("attack", victim)
        if self.game.phase == Phase.NIGHT_WITCH:
            self.skill(potion, target)
        if self.game.phase == Phase.NIGHT_SEER:
            self.skill("inspect", inspect or next(seat for seat in self.game.alive if seat != self.seer))

    def speeches(self):
        for seat in self.game.alive:
            self.game.advance(Speech(seat=seat, text=f"我是{seat}号"))

    def day(self, votes=None):
        self.speeches()
        for seat in self.game.alive:
            self.game.advance(VoteCast(seat=seat, target=(votes or {}).get(seat)))

    def test_deal_and_self_attack(self):
        self.assertEqual(self.game.alive, tuple(range(1, 10)))
        self.assertEqual(len(self.wolves), 3)
        self.assertEqual(len(self.villagers), 3)
        wolf = self.game.request.view.seat
        self.assertIn(wolf, self.wolves)
        self.night(wolf)
        self.assertNotIn(wolf, self.game.alive)
        self.assertEqual(self.payloads(PlayerDied), [PlayerDied(seat=wolf, causes=("attack",))])

    def test_empty_attack_and_abstentions(self):
        self.night()
        self.assertEqual(self.payloads(Announcement), [Announcement(deaths=(), peaceful=True)])
        self.day()
        self.assertIsNone(self.payloads(VoteResult)[0].exiled)
        self.assertEqual((self.game.round_no, self.game.phase), (2, Phase.NIGHT_WOLVES))

    def test_witch_self_save_first_night_and_only_one_antidote(self):
        self.night(self.witch, "heal", self.witch)
        self.assertIn(self.witch, self.game.alive)
        self.assertTrue(self.payloads(Announcement)[0].peaceful)
        self.day()
        self.skill("attack", self.seer)
        self.assertEqual(len(self.payloads(WitchNotified)), 1)
        with self.assertRaises(ValueError):
            self.skill("heal", self.seer)

    def test_witch_self_save_policy(self):
        for policy, first, allowed in (("first_night", False, False), ("never", True, False),
                                       ("always", False, True)):
            with self.subTest(policy=policy):
                self.start(witch_self_save=policy)
                if not first:
                    self.night()
                    self.day()
                self.skill("attack", self.witch)
                heal = SkillUsed(seat=self.witch, skill="heal", target=self.witch)
                self.assertEqual(heal in self.game.request.choices, allowed)
                if allowed:
                    self.game.advance(heal)
                    self.skill("inspect", self.wolves[0])
                    self.assertIn(self.witch, self.game.alive)
                else:
                    with self.assertRaises(ValueError):
                        self.game.advance(heal)

    def test_heal_only_victim_and_no_second_potion_same_night(self):
        self.skill("attack", self.hunter)
        with self.assertRaises(ValueError):
            self.skill("heal", self.seer)
        self.skill("heal", self.hunter)
        with self.assertRaises(ValueError):
            self.game.advance(SkillUsed(seat=self.witch, skill="poison", target=self.seer))
        self.skill("inspect", self.wolves[0])
        self.assertEqual(self.game.phase, Phase.DAY_SPEECH)
        self.assertIn(self.hunter, self.game.alive)

    def test_poison_on_empty_attack_only_once(self):
        victim = self.villagers[0]
        self.night(None, "poison", victim)
        self.assertNotIn(victim, self.game.alive)
        self.assertFalse(self.payloads(Announcement)[0].peaceful)
        self.day()
        self.skill("attack")
        with self.assertRaises(ValueError):
            self.skill("poison", self.hunter)

    def test_poison_blocks_gun_even_with_attack(self):
        for attacked in (False, True):
            with self.subTest(attacked=attacked):
                self.start()
                self.night(self.hunter if attacked else None, "poison", self.hunter)
                causes = ("attack", "poison") if attacked else ("poison",)
                self.assertEqual(self.payloads(PlayerDied), [PlayerDied(seat=self.hunter, causes=causes)])
                self.assertEqual(self.game.phase, Phase.DAY_SPEECH)
                with self.assertRaises(ValueError):
                    self.game.advance(SkillUsed(seat=self.hunter, skill="shoot", target=self.seer))

    def test_attacked_hunter_shoots_after_batch_deaths(self):
        poisoned = self.villagers[0]
        self.night(self.hunter, "poison", poisoned)
        self.assertEqual(self.game.phase, Phase.DEATH_SKILL)
        with self.assertRaises(ValueError):
            self.skill("shoot", poisoned)
        self.skill("shoot", self.wolves[1])
        self.assertNotIn(self.wolves[1], self.game.alive)
        self.assertEqual(self.payloads(SpeechOrder)[0].seats, self.game.alive)
        self.assertEqual(len(self.game.alive), 6)

    def test_exiled_hunter_shoots(self):
        self.night()
        self.day({self.seer: self.hunter})
        self.assertEqual(self.game.phase, Phase.DEATH_SKILL)
        self.skill("shoot", self.wolves[0])
        self.assertEqual(self.game.phase, Phase.NIGHT_WOLVES)
        self.assertEqual([death.causes for death in self.payloads(PlayerDied)], [("exile",), ("shot",)])

    def test_tie_no_exile(self):
        self.night()
        self.day({self.witch: self.seer, self.seer: self.witch})
        result, = self.payloads(VoteResult)
        self.assertIsNone(result.exiled)
        self.assertEqual(result.ballots, tuple(self.payloads(VoteCast)))
        self.assertIn(result, [event.payload for event in self.game.player_view(self.hunter).events])
        self.assertFalse(self.payloads(PlayerDied))
        self.assertEqual([speech.text for speech in self.payloads(Speech)],
                         [f"我是{seat}号" for seat in self.game.alive])

    def test_dead_self_and_out_of_turn_votes_rejected(self):
        self.night(self.witch)
        self.speeches()
        first, second = self.game.alive[:2]
        before = self.game.god_view()
        for seat, target in ((self.witch, first), (first, self.witch), (first, first), (second, first)):
            with self.assertRaises(ValueError):
                self.game.advance(VoteCast(seat=seat, target=target))
        self.assertEqual(self.game.god_view(), before)
        self.game.advance(VoteCast(seat=first, target=second))
        self.assertEqual(self.payloads(VoteCast), [VoteCast(seat=first, target=second)])
        self.assertFalse(any(isinstance(event.payload, VoteCast) for event in self.game.request.view.events))

    def test_eliminate_each_side(self):
        for group, expected in ((self.villagers, "wolves"), (self.wolves, "good"),
                                ([self.seer, self.witch, self.hunter], "wolves")):
            with self.subTest(group=group):
                self.start()
                for victim in group:
                    self.night(victim)
                    if self.game.phase == Phase.DEATH_SKILL:
                        self.skill("shoot")
                    if self.game.phase == Phase.DAY_SPEECH:
                        self.day()
                self.assertEqual(self.game.result, expected)
                self.assertEqual(self.game.phase, Phase.FINISHED)
                validate(self.game.god_view())

    def test_eliminate_all_and_simultaneous_draw(self):
        board = STANDARD_9.model_copy(update={"win_condition": "eliminate_all"})
        self.assertIsNone(winner({Role.WEREWOLF, Role.SEER}, board))
        self.assertEqual(winner({Role.WEREWOLF}, board), "wolves")
        self.assertEqual(winner({Role.SEER}, board), "good")
        self.night(self.wolves[0])
        self.day({self.seer: self.wolves[1]})
        self.night(self.seer)
        self.day({self.hunter: self.witch})
        self.night(self.hunter)
        self.assertIsNone(self.game.result)
        self.skill("shoot", self.wolves[2])
        self.assertEqual(self.game.result, "draw")

    def test_inspection_and_private_views(self):
        wolf = self.wolves[0]
        self.night(self.seer, inspect=wolf)
        self.assertEqual(self.game.player_view(self.seer).inspections, (Inspection(target=wolf, team="wolves"),))
        self.assertEqual(self.game.player_view(wolf).teammates, tuple(self.wolves[1:]))
        villager = self.villagers[0]
        view = self.game.player_view(villager)
        self.assertEqual(view.role, Role.VILLAGER)
        self.assertFalse(view.teammates or view.inspections)
        private = [event.payload for event in view.events if isinstance(event.payload, (
            SkillUsed, RoleAssigned, PlayerDied, WitchNotified, Inspection))]
        self.assertEqual(private, [RoleAssigned(seat=villager, role=Role.VILLAGER)])
        self.assertIn(Announcement(deaths=(self.seer,), peaceful=False), [event.payload for event in view.events])
        self.assertEqual(len(self.payloads(RoleAssigned)), 9)

    def test_inspections_persist_and_choices_are_detached(self):
        request = self.game.request
        request.choices[0].target = 99
        request.view.events[0].payload.board.roles.clear()
        with self.assertRaises(ValueError):
            self.game.advance(request.choices[0])
        self.assertEqual(self.game.board.roles, STANDARD_9.roles)
        self.night(inspect=self.hunter)
        self.day()
        self.night(inspect=self.wolves[0])
        results = self.game.player_view(self.seer).inspections
        self.assertEqual([result.team for result in results], ["good", "wolves"])
        self.assertFalse(self.game.player_view(self.witch).inspections)

    def test_seeded_reproducibility_and_validation(self):
        self.game.run(RandomDecision(42))
        other = GameEngine(seed=42)
        other.run(RandomDecision(42))
        view = self.game.god_view()
        self.assertEqual(view.events, other.god_view().events)
        validate(view)
        with self.assertRaises(ValueError):
            self.game.advance()
        vote = next(event.payload for event in view.events if isinstance(event.payload, VoteCast))
        vote.seat = 99
        with self.assertRaisesRegex(ValueError, "投票"):
            validate(view)

    def test_sqlite_full_log_round_trip(self):
        directory = self.enterContext(TemporaryDirectory())
        store = GameStore(Path(directory) / "game.sqlite3")
        store.initialize()
        with self.assertRaises(ValueError):
            store.save_game(self.game)
        self.game.run(RandomDecision(42))
        saved = store.save_game(self.game)
        self.assertEqual(store.get_game(str(saved.id)), saved)
        self.assertEqual(tuple(player.seat for player in saved.players if player.alive), self.game.alive)
        with closing(sqlite3.connect(store.path)) as connection:
            connection.row_factory = sqlite3.Row
            players = connection.execute("SELECT seat, role FROM players").fetchall()
            self.assertEqual(dict(players), self.roles)
            events = []
            for row in connection.execute("SELECT * FROM events ORDER BY seq"):
                events.append(GameEvent(
                    game_id=row["game_id"], seq=row["seq"], round_no=row["round_no"],
                    phase=row["phase"], created_at=row["created_at"], audience=json.loads(row["audience_json"]),
                    payload={"type": row["event_type"], **json.loads(row["payload_json"])},
                ))
        self.assertEqual(tuple(events), self.game.god_view().events)

    def test_autoplay_rejects_duplicate_death_and_wrong_phase(self):
        self.game.run(RandomDecision(42))
        view = self.game.god_view()
        deaths = [event.payload for event in view.events if isinstance(event.payload, PlayerDied)]
        deaths[1].seat = deaths[0].seat
        with self.assertRaisesRegex(ValueError, "重复死亡"):
            validate(view)
        view = self.game.god_view()
        change = next(event.payload for event in view.events if isinstance(event.payload, PhaseChanged))
        change.next_phase = Phase.DAY_VOTE
        with self.assertRaisesRegex(ValueError, "预期阶段"):
            validate(view)
