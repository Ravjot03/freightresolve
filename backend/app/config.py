from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    anthropic_api_key: SecretStr | None = None
    llm_mode: Literal["fake", "live"] = "fake"
    model_extraction: str = "claude-haiku-5-5"
    model_agent: str = "claude-sonnet-5-6"
    max_spend_usd: Decimal = Decimal("10")
    database_url: str = "sqlite:///var/freightresolve.db"
