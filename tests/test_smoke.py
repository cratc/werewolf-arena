import asyncio
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _client_loop() -> asyncio.AbstractEventLoop:
    """沙箱可能禁止 asyncio 的唤醒套接字，仅在测试中定时检查跨线程任务。"""
    loop = asyncio.new_event_loop()

    def poll() -> None:
        loop.call_later(0.01, poll)

    poll()
    return loop


class SmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.settings = Settings(db_path=Path(directory) / "data" / "test.sqlite3")

    def client(self) -> TestClient:
        return TestClient(create_app(self.settings), backend_options={"loop_factory": _client_loop})

    def test_health(self) -> None:
        with self.client() as client:
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_create_empty_game(self) -> None:
        with self.client() as client:
            response = client.post("/api/games")
        self.assertEqual(response.status_code, 201)
        game = response.json()
        self.assertEqual(response.headers["location"], f"/api/games/{game['id']}")
        self.assertEqual(game["phase"], "waiting")
        self.assertEqual(game["round_no"], 0)
        self.assertEqual(game["players"], [])
        self.assertEqual(
            game["board"]["roles"],
            {"werewolf": 3, "villager": 3, "seer": 1, "witch": 1, "hunter": 1},
        )
        with closing(sqlite3.connect(self.settings.db_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM players").fetchone()[0], 0)
            events = connection.execute(
                "SELECT seq, event_type, payload_json FROM events WHERE game_id = ?", (game["id"],)
            ).fetchall()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][:2], (1, "game_created"))
        self.assertEqual(json.loads(events[0][2])["board"], game["board"])

    def test_get_game_after_restart(self) -> None:
        with self.client() as client:
            created = client.post("/api/games").json()
        with self.client() as client:
            response = client.get(f"/api/games/{created['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), created)

    def test_missing_game(self) -> None:
        with self.client() as client:
            response = client.get("/api/games/missing")
        self.assertEqual(response.status_code, 404)

    def test_placeholder_page(self) -> None:
        with self.client() as client:
            page = client.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertIn("狼人杀斗蛐蛐", page.text)
            for asset in ("/static/style.css", "/static/app.js"):
                self.assertIn(asset, page.text)
                self.assertEqual(client.get(asset).status_code, 200)
