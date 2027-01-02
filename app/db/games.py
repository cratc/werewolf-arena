import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, Field, NonNegativeInt, PositiveInt, computed_field

from app.db import SQLiteStore
from app.engine.events import GameCreated, GameEnded, GameEvent, Result
from app.engine.game import GameEngine
from app.engine.types import BoardConfig, Phase, Role


class PlayerSummary(BaseModel):
    seat: PositiveInt
    name: str
    alive: bool


class Game(BaseModel):
    id: UUID
    board: BoardConfig
    phase: Phase
    round_no: NonNegativeInt
    created_at: AwareDatetime
    players: list[PlayerSummary] = Field(default_factory=list)
    events: tuple[GameEvent, ...] = ()

    @computed_field
    @property
    def result(self) -> Result | None:
        if self.events and isinstance(self.events[-1].payload, GameEnded):
            return self.events[-1].payload.result
        return None


class GameStore(SQLiteStore):
    def create_game(self, board: BoardConfig) -> Game:
        game = Game(
            id=uuid4(),
            board=board,
            phase=Phase.WAITING,
            round_no=0,
            created_at=datetime.now(UTC),
        )
        event = GameEvent(
            game_id=game.id,
            seq=1,
            round_no=game.round_no,
            phase=game.phase,
            created_at=game.created_at,
            audience="public",
            payload=GameCreated(board=game.board),
        )
        game.events = (event,)
        self._save(game, {})
        return game

    def save_game(self, engine: GameEngine) -> Game:
        if engine.phase != Phase.FINISHED:
            raise ValueError("只能保存已结束的对局")
        view = engine.god_view()
        game = Game(
            id=engine.game_id,
            board=engine.board,
            phase=engine.phase,
            round_no=engine.round_no,
            created_at=view.events[0].created_at,
            events=view.events,
            players=[
                PlayerSummary(seat=seat, name=f"{seat}号", alive=seat in view.alive)
                for seat in view.roles
            ],
        )
        self._save(game, view.roles)
        return game

    def _save(self, game: Game, roles: dict[int, Role]) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO games (id, board_json, phase, round_no, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    str(game.id),
                    game.board.model_dump_json(),
                    game.phase,
                    game.round_no,
                    game.created_at.isoformat(),
                ),
            )
            connection.executemany(
                """INSERT INTO players (game_id, seat, name, role, alive)
                   VALUES (?, ?, ?, ?, ?)""",
                ((str(game.id), player.seat, player.name, roles[player.seat], player.alive)
                 for player in game.players),
            )
            connection.executemany(
                """INSERT INTO events
                   (game_id, seq, round_no, phase, event_type, payload_json, audience_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    (
                        str(event.game_id),
                        event.seq,
                        event.round_no,
                        event.phase,
                        event.payload.type,
                        event.payload.model_dump_json(exclude={"type"}),
                        json.dumps(event.audience),
                        event.created_at.isoformat(),
                    )
                    for event in game.events
                ),
            )

    def get_game(self, game_id: str) -> Game | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
            if row is None:
                return None
            players = connection.execute(
                "SELECT seat, name, alive FROM players WHERE game_id = ? ORDER BY seat", (game_id,)
            ).fetchall()
            events = connection.execute(
                "SELECT * FROM events WHERE game_id = ? ORDER BY seq", (game_id,)
            ).fetchall()
        return Game(
            id=row["id"],
            board=BoardConfig.model_validate_json(row["board_json"]),
            phase=row["phase"],
            round_no=row["round_no"],
            created_at=row["created_at"],
            players=[PlayerSummary(**dict(player)) for player in players],
            events=tuple(GameEvent(
                game_id=event["game_id"], seq=event["seq"], round_no=event["round_no"],
                phase=event["phase"], created_at=event["created_at"],
                audience=json.loads(event["audience_json"]),
                payload={"type": event["event_type"], **json.loads(event["payload_json"])},
            ) for event in events),
        )
