import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.main import create_app
from tests.test_smoke import _client_loop

PROFILES = "/api/model-profiles"
BINDINGS = "/api/seat-bindings"
PROFILE = {
    "id": "moon", "name": "月夜", "model": "model-one",
    "base_url": "https://example.test/v1", "api_key": "sk-test-secret-abcd",
}


def client_for(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), backend_options={"loop_factory": _client_loop})


class ProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.settings = Settings(db_path=Path(directory) / "profiles.sqlite3")
        self.client = self.enterContext(client_for(self.settings))

    def create(self, **changes) -> dict:
        response = self.client.post(PROFILES, json={**PROFILE, **changes})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn(PROFILE["api_key"], response.text)
        return response.json()

    def saved_key(self) -> str:
        with closing(sqlite3.connect(self.settings.db_path)) as connection:
            return connection.execute("SELECT api_key FROM model_profiles WHERE id = 'moon'").fetchone()[0]

    def test_profile_lifecycle(self) -> None:
        self.assertEqual(self.client.get(PROFILES).json(), [])
        profile = self.create()
        self.assertEqual(profile["id"], "moon")
        self.assertEqual(profile["temperature"], 0.8)
        self.assertEqual(profile["max_tokens"], 1024)
        self.assertEqual(profile["timeout_seconds"], 60)
        changes = {
            "name": "日出", "base_url": "http://localhost:1234/api", "model": "model-two",
            "temperature": 0, "max_tokens": 2048, "timeout_seconds": 8.5,
        }
        path = f"{PROFILES}/moon"
        updated = self.client.put(path, json=changes)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json(), {**profile, **changes})
        with client_for(self.settings) as restarted:
            self.assertEqual(restarted.get(PROFILES).json(), [updated.json()])
            self.assertEqual(restarted.get(path).json(), updated.json())
            self.assertEqual(restarted.delete(path).status_code, 204)
        self.assertEqual(self.client.get(PROFILES).json(), [])
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_generated_ids_and_unset_or_short_keys(self) -> None:
        payload = {"name": "本地", "base_url": "http://localhost:1234", "model": "local"}
        first = self.client.post(PROFILES, json=payload).json()
        second = self.client.post(PROFILES, json={**payload, "api_key": "tiny"}).json()
        self.assertTrue(first["id"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["api_key"], "")
        self.assertEqual(second["api_key"], "****")

    def test_duplicate_id_does_not_replace_profile(self) -> None:
        profile = self.create()
        duplicate = self.client.post(PROFILES, json={**PROFILE, "name": "重复"})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(self.client.get(PROFILES).json(), [profile])

    def test_invalid_profile_fields(self) -> None:
        self.create()
        for field, value in (
            ("base_url", "ftp://example.test"), ("base_url", "no-url"), ("base_url", "https://"),
            ("temperature", -0.1), ("temperature", 2.1), ("timeout_seconds", 0),
            ("timeout_seconds", -1), ("max_tokens", 0), ("model", "  "),
        ):
            with self.subTest(field=field, value=value):
                response = self.client.post(PROFILES, json={**PROFILE, field: value})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"][-1], field)
                self.assertEqual(self.client.put(f"{PROFILES}/moon", json={field: value}).status_code, 422)

    def test_validation_error_does_not_echo_key(self) -> None:
        response = self.client.post(PROFILES, json={"api_key": PROFILE["api_key"]})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(PROFILE["api_key"], response.text)
        self.assertTrue(response.json()["detail"][0]["msg"])

    def test_missing_profile(self) -> None:
        path = f"{PROFILES}/missing"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.put(path, json={"name": "丢失"}).status_code, 404)
        self.assertEqual(self.client.delete(path).status_code, 404)
        self.assertEqual(self.client.post(f"{path}/test").status_code, 404)

    def test_mask_and_key_replacement(self) -> None:
        profile = self.create()
        path = f"{PROFILES}/moon"
        self.assertEqual(profile["api_key"], "sk-****abcd")
        self.assertEqual(self.client.get(PROFILES).json(), [profile])
        self.assertEqual(self.client.get(path).json(), profile)
        for key in (profile["api_key"], ""):
            response = self.client.put(path, json={**profile, "api_key": key})
            self.assertEqual(response.json(), profile)
            self.assertEqual(self.saved_key(), PROFILE["api_key"])
        response = self.client.put(path, json={"api_key": "sk-replacement-9876"})
        self.assertEqual(response.json()["api_key"], "sk-****9876")
        self.assertEqual(self.saved_key(), "sk-replacement-9876")
        self.assertNotIn("sk-replacement-9876", self.client.get(PROFILES).text)

    def test_set_and_clear_binding(self) -> None:
        rows = self.client.get(BINDINGS).json()
        self.assertEqual([row["seat"] for row in rows], list(range(1, 13)))
        self.assertTrue(all(row["profile_id"] is None for row in rows))
        self.create()
        path = f"{BINDINGS}/12"
        bound = self.client.put(path, json={"profile_id": "moon"})
        self.assertEqual(bound.status_code, 200)
        self.assertEqual(bound.json()["profile_id"], "moon")
        with client_for(self.settings) as restarted:
            self.assertEqual(restarted.get(BINDINGS).json()[-1], bound.json())
            self.assertIsNone(restarted.put(path, json={"profile_id": None}).json()["profile_id"])
        self.assertEqual(self.client.get(BINDINGS).json(), rows)

    def test_invalid_binding_preserves_existing_choice(self) -> None:
        self.create()
        self.client.put(f"{BINDINGS}/1", json={"profile_id": "moon"})
        missing = self.client.put(f"{BINDINGS}/1", json={"profile_id": "unknown"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get(BINDINGS).json()[0]["profile_id"], "moon")
        for seat in (0, 13):
            response = self.client.put(f"{BINDINGS}/{seat}", json={"profile_id": None})
            self.assertEqual(response.status_code, 422)

    def test_delete_unbinds_only_matching_seats(self) -> None:
        self.create()
        self.create(id="sun", model="other")
        for seat, profile_id in ((1, "moon"), (2, "sun"), (3, "moon")):
            self.client.put(f"{BINDINGS}/{seat}", json={"profile_id": profile_id, "persona": "保留"})
        self.client.delete(f"{PROFILES}/moon")
        rows = self.client.get(BINDINGS).json()
        self.assertEqual(len(rows), 12)
        self.assertEqual([row["profile_id"] for row in rows[:3]], [None, "sun", None])
        self.assertTrue(all(row["persona"] == "保留" for row in rows[:3]))

    def test_probe_path_authorization_timeout_cap_and_limit(self) -> None:
        self.create(base_url="https://example.test/v1/")
        entries = [{"id": f"model-{index}"} for index in range(25)]
        upstream = httpx.Response(200, json={"data": entries})
        with patch.object(httpx.AsyncClient, "get", return_value=upstream) as get:
            response = self.client.post(f"{PROFILES}/moon/test")
        get.assert_awaited_once_with(
            "https://example.test/v1/models", headers={"Authorization": f"Bearer {PROFILE['api_key']}"},
            timeout=15,
        )
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["status_code"], 200)
        self.assertGreaterEqual(result["latency_ms"], 0)
        self.assertEqual(result["model_count"], 25)
        self.assertEqual(result["models"], [entry["id"] for entry in entries[:20]])

    def test_probe_without_version_or_key_respects_short_timeout(self) -> None:
        self.create(base_url="http://localhost:1234", api_key="", timeout_seconds=2.5)
        upstream = httpx.Response(200, json={"data": []})
        with patch.object(httpx.AsyncClient, "get", return_value=upstream) as get:
            result = self.client.post(f"{PROFILES}/moon/test").json()
        get.assert_awaited_once_with("http://localhost:1234/models", headers={}, timeout=2.5)
        self.assertTrue(result["ok"])

    def test_probe_unauthorized_does_not_echo_upstream_body(self) -> None:
        self.create()
        upstream = httpx.Response(401, text=PROFILE["api_key"])
        with patch.object(httpx.AsyncClient, "get", return_value=upstream):
            response = self.client.post(f"{PROFILES}/moon/test")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(PROFILE["api_key"], response.text)
        result = response.json()
        self.assertFalse(result["ok"])
        self.assertEqual(result["status_code"], 401)
        self.assertIn("401", result["error"])
        self.assertEqual(result["models"], [])

    def test_probe_network_errors(self) -> None:
        self.create()
        for failure, message in ((httpx.ReadTimeout("slow"), "超时"), (httpx.ConnectError("offline"), "连接失败")):
            with self.subTest(message=message), patch.object(httpx.AsyncClient, "get", side_effect=failure):
                response = self.client.post(f"{PROFILES}/moon/test")
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertFalse(result["ok"])
                self.assertIsNone(result["status_code"])
                self.assertIn(message, result["error"])

    def test_probe_malformed_model_list(self) -> None:
        self.create()
        with patch.object(httpx.AsyncClient, "get", return_value=httpx.Response(200, text="not JSON")):
            result = self.client.post(f"{PROFILES}/moon/test").json()
        self.assertFalse(result["ok"])
        self.assertEqual(result["status_code"], 200)
        self.assertTrue(result["error"])


class ConfigImportTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        config = directory / "config.toml"
        config.write_text(
            f'db_path = "{directory / "import.sqlite3"}"\n'
            '[ai]\nbase_url = "https://example.test/v1"\nkey = "sk-config-only-1234"\nmodel = "local"\n',
            encoding="utf-8",
        )
        with patch.dict(os.environ, clear=True):
            self.settings = load_settings(config)

    def test_import_default_on_first_start_only(self) -> None:
        with client_for(self.settings) as client:
            profile, = client.get(PROFILES).json()
            self.assertEqual(profile["name"], "default")
            self.assertEqual(profile["model"], "local")
            self.assertEqual(profile["base_url"], "https://example.test/v1")
            self.assertEqual(profile["api_key"], "sk-****1234")
            self.assertTrue(all(row["profile_id"] is None for row in client.get(BINDINGS).json()))
        self.settings.ai.model = "changed"
        with client_for(self.settings) as client:
            self.assertEqual(client.get(PROFILES).json(), [profile])

    def test_skip_import_if_other_profile_exists(self) -> None:
        with client_for(Settings(db_path=self.settings.db_path)) as client:
            existing = client.post(PROFILES, json=PROFILE).json()
        with client_for(self.settings) as client:
            self.assertEqual(client.get(PROFILES).json(), [existing])
