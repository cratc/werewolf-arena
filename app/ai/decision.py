import asyncio
from random import Random
from time import monotonic

import httpx

from app.engine.decision import DecisionRequest, RandomDecision
from app.engine.events import DecisionRecord, FallbackReason, PlayerAction, Speech

from .client import chat_completion
from .parse import parse_output
from .profiles import ModelProfile
from .prompt import build_messages


class ModelDecision:
    def __init__(self, profiles: dict[int, ModelProfile], *, game_timeout: float = 300):
        self._profiles = profiles
        self._deadline = monotonic() + game_timeout
        self._random = RandomDecision()
        self._templates = Random()

    def choose(self, request: DecisionRequest) -> PlayerAction:
        profile = self._profiles.get(request.view.seat)
        if profile is None:
            return self._fallback(request, "unbound")
        if request.round_no > 20:
            return self._fallback(request, "round_limit")
        if monotonic() >= self._deadline:
            return self._fallback(request, "game_timeout")

        messages = build_messages(request)
        reason: FallbackReason
        for attempt in range(2):
            remaining = self._deadline - monotonic()
            if remaining <= 0:
                return self._fallback(request, "game_timeout")
            try:
                output = asyncio.run(chat_completion(profile, messages, remaining))
            except (TimeoutError, httpx.TimeoutException):
                reason = "timeout"
            except (httpx.HTTPError, httpx.InvalidURL, OSError):
                reason = "http_error"
            except (ValueError, RecursionError):
                reason = "invalid_output"
            else:
                try:
                    return parse_output(output, request)
                except (ValueError, RecursionError) as error:
                    reason = "invalid_output"
                    if not attempt:
                        messages = [
                            *messages,
                            {"role": "assistant", "content": output},
                            {"role": "user", "content": f"上次输出错误：{error}。请修正并只返回 JSON。"},
                        ]
        return self._fallback(request, reason)

    def _fallback(self, request: DecisionRequest, reason: FallbackReason) -> PlayerAction:
        action = self._random.choose(request).model_copy()
        if isinstance(action, Speech):
            context = "第一轮信息还不多" if request.round_no == 1 else f"现在只剩{len(request.view.alive)}个人了"
            action.text = context + self._templates.choice((
                "，我想先听清楚大家怀疑谁，尤其是理由前后能不能对上。别急着跟票，等把几种说法都比一比再决定吧。",
                "，我会重点看谁只报结论却不讲依据。大家投票前最好说清楚自己的判断，免得被人带着节奏走。",
            ))
        action.decision = DecisionRecord(
            seat=action.seat, source="template" if isinstance(action, Speech) else "random",
            fallback=True, reason=reason,
        )
        return action
