import asyncio
import re
from time import perf_counter
from typing import Annotated
from uuid import uuid4

import httpx
from pydantic import (
    AfterValidator, AnyHttpUrl, BaseModel, Field, SecretStr, StringConstraints,
    field_serializer, field_validator,
)


def _base_url(value: str) -> str:
    url = AnyHttpUrl(value)
    if not value.lower().startswith(("http://", "https://")):
        raise ValueError("请填写完整的 HTTP 或 HTTPS 地址")
    if url.username or url.password or url.query is not None or url.fragment is not None:
        raise ValueError("接口根地址不能包含凭据、查询参数或片段")
    return str(url).rstrip("/")


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
BaseUrl = Annotated[Label, AfterValidator(_base_url)]
Temperature = Annotated[float, Field(ge=0, le=2)]
TokenLimit = Annotated[int, Field(gt=0, le=2**63 - 1)]
Timeout = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class ModelProfile(BaseModel):
    id: str = Field(default="", validate_default=True)
    name: Label
    base_url: BaseUrl
    api_key: SecretStr = SecretStr("")
    model: Label
    temperature: Temperature = 0.8
    max_tokens: TokenLimit = 1024
    timeout_seconds: Timeout = 60

    @field_validator("id")
    @classmethod
    def profile_id(cls, value: str) -> str:
        value = value.strip()
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("档案 ID 必须是单个路径段")
        return value or uuid4().hex

    @field_serializer("api_key", when_used="json")
    def masked_key(self, secret: SecretStr) -> str:
        key = secret.get_secret_value()
        if not key:
            return ""
        if len(key) <= 4:
            return "****"
        prefix = "sk-" if key.startswith("sk-") else ""
        return f"{prefix}****{key[-4:]}"


class ProfileUpdate(BaseModel):
    id: str | None = None
    name: Label | None = None
    base_url: BaseUrl | None = None
    api_key: SecretStr = SecretStr("")
    model: Label | None = None
    temperature: Temperature | None = None
    max_tokens: TokenLimit | None = None
    timeout_seconds: Timeout | None = None

    def replacement_key(self) -> str | None:
        key = self.api_key.get_secret_value()
        if not key or re.fullmatch(r"(?:sk-)?\*{4,}.{0,4}", key):
            return None
        return key


class BindingUpdate(BaseModel):
    profile_id: str | None
    persona: str | None = None


class SeatBinding(BindingUpdate):
    seat: int = Field(ge=1, le=12)


class ConnectionResult(BaseModel):
    ok: bool
    status_code: int | None
    latency_ms: int
    model_count: int
    models: list[str]
    error: str | None


class _ModelEntry(BaseModel):
    id: str


class _ModelList(BaseModel):
    data: list[_ModelEntry]


async def check_connection(profile: ModelProfile) -> ConnectionResult:
    key = profile.api_key.get_secret_value()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    timeout = min(profile.timeout_seconds, 15)
    status_code = None
    model_count = 0
    models = []
    error = None
    start = perf_counter()
    try:
        async with asyncio.timeout(timeout), httpx.AsyncClient(trust_env=False) as client:
            response = await client.get(f"{profile.base_url}/models", headers=headers, timeout=timeout)
        status_code = response.status_code
        if response.is_success:
            payload = _ModelList.model_validate_json(response.content)
            model_count = len(payload.data)
            models = [entry.id for entry in payload.data[:20]]
        elif status_code == 401:
            error = "HTTP 401：认证失败，请检查 API Key"
        else:
            error = f"模型服务返回 HTTP {status_code}"
    except (TimeoutError, httpx.TimeoutException):
        error = f"连接超时（{timeout:g} 秒）"
    except (httpx.HTTPError, httpx.InvalidURL, OSError, UnicodeError):
        error = "连接失败，请检查接口地址、密钥格式和网络"
    except ValueError:
        error = "服务未返回有效的模型列表"
    return ConnectionResult(
        ok=error is None,
        status_code=status_code,
        latency_ms=round((perf_counter() - start) * 1000),
        model_count=model_count,
        models=models,
        error=error,
    )
