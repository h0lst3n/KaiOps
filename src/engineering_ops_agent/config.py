from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from engineering_ops_agent.schemas import Environment

BASE_DIR = Path(__file__).resolve().parents[2]

ReasoningEffort = Literal["none", "low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    app_name: str = "Engineering Ops Agent"
    app_version: str = "0.1.1"
    debug: bool = False
    environment: Environment = Environment.DEVELOPMENT
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-6-luna"
    openai_reasoning_effort: ReasoningEffort | None = "low"
    openai_timeout_seconds: int = Field(default=60, gt=0)
    openai_max_retries: int = Field(default=0, ge=0)
    llm_max_output_tokens: int = Field(default=4096, gt=0)
    llm_deadline_seconds: int = Field(default=90, gt=0)

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8"
    )

    def get_openai_api_key(self) -> SecretStr:
        key = self.openai_api_key
        if key is None or not key.get_secret_value().strip():
            raise RuntimeError("There is no API key")

        return key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
