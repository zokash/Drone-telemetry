"""Settings, read from environment variables or the .env file."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    # No default: the app refuses to start without a real secret.
    jwt_secret: str = Field(min_length=32)
    token_minutes: int = 60

    crash_log_dir: str = "crash_log"
    flush_seconds: float = 0.05  # how often readings are forced to disk
    batch_seconds: float = 5.0   # how often readings are moved into Postgres
    lost_after_seconds: float = 3.0


settings = Settings()
