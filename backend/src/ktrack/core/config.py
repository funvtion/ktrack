"""运行期配置。所有值来自环境变量或 .env，代码里不留生产口令。"""

from __future__ import annotations

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "development"
    secret_key: str = "change-me-in-prod-at-least-32-bytes"
    access_token_expire_minutes: int = 120
    refresh_token_expire_days: int = 7

    database_url: str = "postgresql+asyncpg://ktrack:ktrack_dev_only@127.0.0.1:5432/ktrack"
    test_database_url: str = (
        "postgresql+asyncpg://ktrack:ktrack_dev_only@127.0.0.1:5432/ktrack_test"
    )
    run_db_integration_tests: bool = False
    redis_url: str = "redis://127.0.0.1:6379/0"

    llm_provider: str = "template"
    llm_cassette_path: str = "models/cassettes/explanations.jsonl"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_model: str = ""

    random_seed: int = 20261006
    data_dir: str = "data"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
