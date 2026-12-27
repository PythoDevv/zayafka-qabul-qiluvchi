from __future__ import annotations

from functools import cached_property

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    env: str = "prod"  # "dev" enables DEV_AUTH_USER_ID (browser testing without Telegram)
    bot_token: str = ""
    webapp_url: str = ""  # https://<domain>/  — Mini App URL
    database_url: str = "postgresql+asyncpg://zayavka:zayavka@postgres:5432/zayavka"
    redis_url: str = "redis://redis:6379/0"
    admin_ids: str = ""  # comma separated Telegram IDs
    timezone: str = "Asia/Tashkent"

    # Helper (yordamchi) user account — reads OLD pending join requests via MTProto.
    tg_api_id: int = 0
    tg_api_hash: str = ""
    helper_session: str = ""  # Telethon StringSession (python -m app.helper_login)

    # initData is accepted for this long after the Mini App was opened.
    auth_max_age: int = 7 * 24 * 3600
    dev_auth_user_id: int = 0

    # Approver tuning
    approve_concurrency: int = 8
    approve_batch: int = 50
    scan_interval_minutes: int = 30

    @field_validator("tg_api_id", "dev_auth_user_id", mode="before")
    @classmethod
    def _blank_int(cls, v: object) -> object:
        return 0 if v in ("", None) else v

    @cached_property
    def admin_id_set(self) -> set[int]:
        return {int(x) for x in self.admin_ids.replace(" ", "").split(",") if x}

    @property
    def helper_enabled(self) -> bool:
        return bool(self.tg_api_id and self.tg_api_hash and self.helper_session)


settings = Settings()
