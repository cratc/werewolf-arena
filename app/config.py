import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

from app.ai import AIConfig

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseModel):
    db_path: Path
    ai: AIConfig = Field(default_factory=AIConfig)


def load_settings(path: Path = ROOT / "config.toml") -> Settings:
    values = {}
    if path.is_file():
        with path.open("rb") as config_file:
            values = tomllib.load(config_file)

    ai = values.get("ai", {})
    return Settings(
        db_path=ROOT / os.getenv("WEREWOLF_DB_PATH", values.get("db_path", "data/werewolf.sqlite3")),
        ai=AIConfig(
            base_url=os.getenv("AI_BASE_URL", ai.get("base_url", "")),
            key=os.getenv("AI_API_KEY", ai.get("key", "")),
            model=os.getenv("AI_MODEL", ai.get("model", "")),
        ),
    )
