"""只声明模型接口配置，暂不连接任何服务。"""

from pydantic import BaseModel, Field, SecretStr


class AIConfig(BaseModel):
    base_url: str = ""
    key: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    model: str = ""
