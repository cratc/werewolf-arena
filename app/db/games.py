import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, Field, NonNegativeInt, PositiveInt

from app.engine.events import GameCreated, GameEvent
from app.engine.types import BoardConfig, Phase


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


class GameStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self._connect() as connection:
            connection.executescript(schema)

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
            connection.execute(
                """INSERT INTO events
                   (game_id, seq, round_no, phase, event_type, payload_json, audience_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(event.game_id),
                    event.seq,
                    event.round_no,
                    event.phase,
                    event.payload.type,
                    event.payload.model_dump_json(exclude={"type"}),
                    json.dumps(event.audience),
                    event.created_at.isoformat(),
                ),
            )
        return game

    def get_game(self, game_id: str) -> Game | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
            if row is None:
                return None
            players = connection.execute(
                "SELECT seat, name, alive FROM players WHERE game_id = ? ORDER BY seat", (game_id,)
            ).fetchall()
        return Game(
            id=row["id"],
            board=BoardConfig.model_validate_json(row["board_json"]),
            phase=row["phase"],
            round_no=row["round_no"],
            created_at=row["created_at"],
            players=[PlayerSummary(**dict(player)) for player in players],
        )
