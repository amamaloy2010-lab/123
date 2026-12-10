from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    host: str = "0.0.0.0"
    port: int = 8000
    secret_key: str = "dev_secret_key_change_me"
    worker_key: str = "dev_worker_key_change_me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    database_url: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'worker.db').as_posix()}"
    plugins_dir: Path = BASE_DIR / "plugins"
    bot_token: str = ""
    bot_username: str = ""
    billing_enabled: bool = False
    control_url: str = ""
    # Прокси только для запросов к funpay.com (RBXCRATE/Roblox идут напрямую).
    # Формат: http://user:pass@host:port  (https-схема тоже принимается)
    funpay_proxy: str = ""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
