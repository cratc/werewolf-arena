import asyncio

import httpx

from .profiles import ModelProfile


async def chat_completion(profile: ModelProfile, messages: list[dict[str, str]], remaining: float) -> str:
    key = profile.api_key.get_secret_value()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    timeout = min(profile.timeout_seconds, remaining)
    async with asyncio.timeout(timeout), httpx.AsyncClient(trust_env=False) as client:
        response = await client.post(
            f"{profile.base_url}/chat/completions",
            headers=headers,
            json={
                "model": profile.model, "temperature": profile.temperature,
                "max_tokens": profile.max_tokens, "stream": False, "messages": messages,
            },
            timeout=timeout,
        )
    if not response.is_success:
        raise httpx.HTTPError(f"HTTP {response.status_code}")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("模型响应缺少消息") from error
    if not isinstance(content, str):
        raise ValueError("模型响应不是文本")
    return content
