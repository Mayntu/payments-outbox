from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_key: str
    database_url: str
    rabbitmq_url: str
    outbox_poll_interval: int = 2
    gateway_success_rate: float = 0.9
    log_format: str = "console"


settings = Settings()  # type: ignore[call-arg]
