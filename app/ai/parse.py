import json
import re

from app.engine.decision import DecisionRequest
from app.engine.events import DecisionRecord, PlayerAction, SkillUsed, Speech


def action_spec(action: PlayerAction) -> dict[str, str | int | None]:
    if isinstance(action, SkillUsed):
        return {"type": action.skill, "target": action.target}
    if isinstance(action, Speech):
        return {"type": "speech", "target": None}
    return {"type": "vote", "target": action.target}


def _normalize_quotes(match: re.Match) -> str:
    token = match.group()
    if token.startswith('"'):
        return token
    content = token[1:-1].replace("\\'", "'").replace('"', '\\"')
    return f'"{content}"'


def _object(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        raise ValueError("未找到 JSON 对象")
    decoder = json.JSONDecoder()
    try:
        return decoder.raw_decode(text, start)[0]
    except json.JSONDecodeError:
        normalized = re.sub(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""", _normalize_quotes, text[start:])
        try:
            return decoder.raw_decode(normalized)[0]
        except json.JSONDecodeError as error:
            raise ValueError("JSON 格式错误，请使用双引号") from error


def parse_output(text: str, request: DecisionRequest) -> PlayerAction:
    data = _object(text)
    reasoning = data.get("reasoning")
    if not isinstance(reasoning, str) or not reasoning.strip():
        raise ValueError("reasoning 必须是非空字符串")
    reasoning.encode("utf-8")
    spec = data.get("action")
    if not isinstance(spec, dict) or not isinstance(spec.get("type"), str):
        raise ValueError("缺少 action.type")
    if "target" not in spec or (spec["target"] is not None and type(spec["target"]) is not int):
        raise ValueError("action.target 必须是整数座位号或 null")
    candidates = [choice for choice in request.choices if action_spec(choice)["type"] == spec["type"]]
    if not candidates:
        raise ValueError("action.type 不在可选动作内")
    for choice in candidates:
        if action_spec(choice)["target"] != spec["target"]:
            continue
        action = choice.model_copy()
        if isinstance(action, Speech):
            speech = data.get("speech")
            if not isinstance(speech, str) or not 50 <= len(speech.strip()) <= 200:
                raise ValueError("speech 必须是 50-200 字的公开发言")
            speech.encode("utf-8")
            action.text = speech.strip()
        action.decision = DecisionRecord(seat=action.seat, reasoning=reasoning.strip())
        return action
    raise ValueError("action.target 不在该动作的可选目标内")
