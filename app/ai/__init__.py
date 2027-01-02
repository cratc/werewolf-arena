"""兼容配置文件与环境变量中的单模型设置。"""

from pydantic import BaseModel, Field, SecretStr


class AIConfig(BaseModel):
    base_url: str = ""
    key: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    model: str = ""
