import unittest
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from app.engine.decision import RandomDecision
from app.engine.events import (
    Announcement, PlayerDied, RoleAssigned, SkillUsed, Speech, VoteCast, VoteResult,
)
from app.engine.game import GameEngine
from app.engine.replay import replay
from app.engine.types import Phase, Role


def play(seed=42):
    game = GameEngine(seed=seed)
    game.run(RandomDecision(seed))
    return game.god_view()


def first(events, kind):
    return next(event for event in events if isinstance(event.payload, kind))


class ReplayTests(unittest.TestCase):
    def test_random_round_trips(self):
        for seed in range(20):
            with self.subTest(seed=seed):
                original = play(seed)
                self.assertEqual(replay(original.events), original)

    def test_every_unfinished_prefix_stops_at_exact_event(self):
        events = play().events
        roles = {}
        alive = set()
        for event in events[:-1]:
            payload = event.payload
            if isinstance(payload, RoleAssigned):
                roles[payload.seat] = payload.role
                alive.add(payload.seat)
            elif isinstance(payload, PlayerDied):
                alive.remove(payload.seat)
            prefix = events[:event.seq]
            view = replay(prefix)
            self.assertEqual(view.events, prefix, event.seq)
            self.assertEqual(view.roles, roles, event.seq)
            self.assertEqual(view.alive, tuple(sorted(alive)), event.seq)
            self.assertIsNone(view.result, event.seq)

    def test_preserves_speech_text(self):
        game = GameEngine(seed=42)
        game.advance()
        while game.phase != Phase.DAY_SPEECH:
            game.advance(game.request.choices[0])
        speech = Speech(seat=game.request.view.seat, text="昨晚是平安夜吗？\n我先听后置位。")
        game.advance(speech)
        original = game.god_view()
        view = replay(iter(original.events))
        self.assertEqual(view.events[-1].payload, speech)
        self.assertEqual(view, original)

    def test_empty_and_wrong_first_event(self):
        with self.assertRaisesRegex(ValueError, "空"):
            replay([])
        with self.assertRaisesRegex(ValueError, "seq=1:.*GameCreated"):
            replay(play().events[1:])

    def test_invalid_deal(self):
        events = play().events
        cards = [event for event in events if isinstance(event.payload, RoleAssigned)]
        cards[0].payload.role = cards[1].payload.role = Role.SEER
        with self.assertRaisesRegex(ValueError, f"seq={cards[1].seq}:"):
            replay(events)
        cards[0].payload.seat = cards[1].payload.seat
        with self.assertRaisesRegex(ValueError, f"seq={cards[0].seq}:"):
            replay(events)

    def test_illegal_action(self):
        events = play().events
        attack = first(events, SkillUsed)
        attack.payload.target = 99
        with self.assertRaisesRegex(ValueError, f"seq={attack.seq}:.*非法行动"):
            replay(events)

    def test_changed_legal_vote_or_published_ballot(self):
        for kind in (VoteCast, VoteResult):
            with self.subTest(kind=kind):
                events = play().events
                result = first(events, VoteResult)
                ballots = result.payload.ballots
                vote = first(events, VoteCast).payload if kind == VoteCast else ballots[0]
                vote.target = None if vote.target is not None else ballots[1].seat
                with self.assertRaisesRegex(ValueError, f"seq={result.seq}:.*payload"):
                    replay(events)

    def test_changed_death_or_announcement(self):
        events = play().events
        death = first(events, PlayerDied)
        death.payload.causes = ("duel",)
        with self.assertRaisesRegex(ValueError, f"seq={death.seq}:.*payload"):
            replay(events)
        events = play().events
        announcement = first(events, Announcement)
        announcement.payload.deaths = (99,)
        with self.assertRaisesRegex(ValueError, f"seq={announcement.seq}:.*payload"):
            replay(events)

    def test_deleted_event(self):
        events = play().events
        missing = first(events, VoteCast).seq
        with self.assertRaisesRegex(ValueError, f"seq={missing}:.*不连续"):
            replay(events[:missing - 1] + events[missing:])

    def test_changed_round_phase_or_audience(self):
        events = play().events
        speech = first(events, Speech)
        for field, value in (("round_no", 0), ("phase", Phase.DEAL), ("audience", "referee")):
            with self.subTest(field=field):
                changed = list(events)
                changed[speech.seq - 1] = speech.model_copy(update={field: value})
                with self.assertRaisesRegex(ValueError, f"seq={speech.seq}:.*{field}"):
                    replay(changed)

    def test_extra_event_after_end(self):
        events = play().events
        extra = events[-1].model_copy(update={"seq": len(events) + 1})
        with self.assertRaisesRegex(ValueError, f"seq={extra.seq}:"):
            replay((*events, extra))

    def test_uses_first_game_id_and_ignores_clock_for_comparison(self):
        events = play().events
        events[0].game_id = uuid4()
        events[1].created_at += timedelta(days=1)
        view = replay(events)
        self.assertEqual({event.game_id for event in view.events}, {events[0].game_id})
        self.assertEqual(view.events[1].created_at, events[1].created_at)

    def test_input_and_replayed_log_are_independent(self):
        events = play().events
        original = deepcopy(events)
        view = replay(events)
        self.assertEqual(events, original)
        view.events[0].payload.board.roles.clear()
        self.assertEqual(events, original)
        first(events, VoteResult).payload.ballots[0].seat = 99
        self.assertEqual(first(view.events, VoteResult), first(original, VoteResult))
