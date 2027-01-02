import asyncio
import json
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.decision import ModelDecision
from app.ai.profiles import BindingUpdate, ModelProfile
from app.config import Settings
from app.db.games import GameStore
from app.db.profiles import ProfileStore
from app.engine.events import DecisionRecord, Speech
from app.engine.game import GameEngine
from app.engine.replay import replay
from app.main import create_app
from tests.test_prompt import ROLES, first_day
from tests.test_smoke import _client_loop


PROFILE = ModelProfile(
    name="模拟", model="test", base_url="https://mock.invalid/v1/", api_key="sk-not-real",
    temperature=0.3, max_tokens=420, timeout_seconds=7,
)
SPEECH = "我先说一下自己的看法，大家别只看谁声音大就跟票，先把怀疑对象和具体理由说清楚，再看看前后有没有矛盾。"


def response(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def opening():
    game = GameEngine(fixed_roles=ROLES)
    game.advance()
    return game


@pytest.mark.parametrize(("invalid", "message"), [
    ("垃圾", "未找到 JSON"),
    ('{"reasoning":"试探", "action":{"type":"attack","target":10}}', "action.target"),
])
def test_retry_includes_bad_output_and_error_then_succeeds(invalid, message):
    game = opening()
    valid = '{"reasoning":"私密依据", "action":{"type":"attack","target":5}}'
    with patch.object(httpx.AsyncClient, "post", side_effect=[response(invalid), response(valid)]) as post:
        action = ModelDecision({1: PROFILE}).choose(game.request)
    assert post.await_count == 2
    first, second = post.await_args_list
    assert first.args[0] == "https://mock.invalid/v1/chat/completions"
    assert first.kwargs["headers"] == {"Authorization": "Bearer sk-not-real"}
    assert first.kwargs["timeout"] == 7
    body = first.kwargs["json"]
    assert body["temperature"] == 0.3 and body["max_tokens"] == 420
    assert body["model"] == "test" and body["stream"] is False
    retried = second.kwargs["json"]["messages"]
    assert retried[:-2] == body["messages"]
    assert retried[-2] == {"role": "assistant", "content": invalid}
    assert message in retried[-1]["content"]
    record, attack, *_ = game.advance(action)
    assert record.audience == "referee" and record.payload.reasoning == "私密依据"
    assert not record.payload.fallback and attack.payload.target == 5
    for seat in ROLES:
        assert "私密依据" not in str(game.player_view(seat))
    assert replay(game.god_view().events) == game.god_view()


@pytest.mark.parametrize(("failure", "reason"), [
    (response("不是 JSON"), "invalid_output"),
    (httpx.Response(200, json={"choices": []}), "invalid_output"),
    (httpx.ReadTimeout("超时"), "timeout"),
    (httpx.ConnectError("断网"), "http_error"),
    (httpx.Response(401, text="sk-not-real"), "http_error"),
])
def test_two_failures_fall_back_to_legal_action(failure, reason):
    game = opening()
    with patch.object(httpx.AsyncClient, "post", side_effect=[failure, failure]) as post:
        action = ModelDecision({1: PROFILE}).choose(game.request)
    assert post.await_count == 2
    record, attack, *_ = game.advance(action)
    assert record.payload == DecisionRecord(seat=1, fallback=True, source="random", reason=reason)
    assert attack.payload.skill == "attack" and attack.payload.decision is None
    assert "sk-not-real" not in str(game.god_view())


def test_bad_speech_gets_template_and_a_private_fallback_record():
    game = first_day()
    with patch.object(httpx.AsyncClient, "post", return_value=response("?")) as post:
        action = ModelDecision({1: PROFILE}).choose(game.request)
    record, spoken = game.advance(action)
    assert post.await_count == 2
    assert record.payload.fallback and record.payload.source == "template"
    assert spoken.audience == "public" and isinstance(spoken.payload, Speech)
    assert 50 <= len(spoken.payload.text) <= 200
    assert replay(game.god_view().events[:-1]).events[-1] == record


def test_unbound_and_expired_games_do_not_call_model():
    with patch.object(httpx.AsyncClient, "post") as post:
        for profiles, reason in (({}, "unbound"), ({1: PROFILE}, "game_timeout")):
            game = opening()
            game.run(ModelDecision(profiles, game_timeout=0))
            assert game.result is not None
            view = game.god_view()
            record = next(event.payload for event in view.events if isinstance(event.payload, DecisionRecord))
            assert record.source == "random" and record.fallback and record.reason == reason
            assert replay(view.events) == view
    post.assert_not_awaited()


def test_total_budget_cancels_in_flight_call_and_skips_retry():
    async def slow(*args, **kwargs):
        await asyncio.sleep(10)

    game = opening()
    with patch.object(httpx.AsyncClient, "post", side_effect=slow) as post:
        action = ModelDecision({1: PROFILE}, game_timeout=0.1).choose(game.request)
    assert action.decision.reason == "game_timeout"
    assert post.await_count == 1 and post.await_args.kwargs["timeout"] <= 0.1


def test_stalemate_stops_model_calls_after_twenty_rounds():
    request = replace(opening().request, round_no=21)
    with patch.object(httpx.AsyncClient, "post") as post:
        action = ModelDecision({1: PROFILE}).choose(request)
    assert action.decision.fallback and action.decision.reason == "round_limit"
    post.assert_not_awaited()


def test_model_game_through_api_and_sqlite_replay(tmp_path):
    settings = Settings(db_path=tmp_path / "game.db")
    profiles = ProfileStore(settings.db_path)
    profiles.initialize()
    for seat in ROLES:
        profile = PROFILE.model_copy(update={"id": str(seat), "model": f"model-{seat}"})
        profiles.create_profile(profile)
        profiles.set_binding(seat, BindingUpdate(profile_id=profile.id))
    models = set()

    def complete(url, **kwargs):
        body = kwargs["json"]
        models.add(body["model"])
        seat = body["model"].split("-")[1]
        system, prompt = body["messages"]
        assert f"你是{seat}号" in system["content"]
        assert "裁判专用" not in str(body)
        choices = json.loads(prompt["content"].split("合法动作：")[-1].splitlines()[0])
        choice = choices[-1] if choices[0]["type"] == "attack" else choices[0]
        output = {"reasoning": f"裁判专用-{seat}", "action": choice}
        if choice["type"] == "speech":
            output["speech"] = SPEECH
        return response(json.dumps(output))

    with (
        TestClient(create_app(settings), backend_options={"loop_factory": _client_loop}) as client,
        patch("app.main.GameEngine", side_effect=lambda board: GameEngine(board, fixed_roles=ROLES)),
        patch.object(httpx.AsyncClient, "post", side_effect=complete),
    ):
        created = client.post("/api/games", json={"ai_mode": "model"})
        assert created.status_code == 201
        game = client.get(created.headers["location"]).json()
    assert models == {f"model-{seat}" for seat in ROLES}
    assert game == created.json()
    assert game["phase"] == "finished" and game["result"] == "good"
    assert "sk-not-real" not in str(game)
    records = [event for event in game["events"] if event["payload"]["type"] == "decision"]
    assert records and all(not event["payload"]["fallback"] for event in records)
    assert all(event["audience"] == "referee" and event["payload"]["reasoning"] for event in records)
    assert all("裁判专用" not in str(event) for event in game["events"] if event["audience"] != "referee")
    assert any(event["audience"] == "public" and event["payload"].get("text") == SPEECH for event in game["events"])
    saved = GameStore(settings.db_path).get_game(game["id"])
    assert replay(saved.events).events == saved.events


def test_random_mode_and_validation(tmp_path):
    settings = Settings(db_path=tmp_path / "game.db")
    with TestClient(create_app(settings), backend_options={"loop_factory": _client_loop}) as client:
        assert client.post("/api/games", json={"ai_mode": "other"}).status_code == 422
        created = client.post("/api/games", json={"ai_mode": "random"})
        assert created.status_code == 201
        assert created.json()["phase"] == "finished"
        assert client.get(created.headers["location"]).json() == created.json()
