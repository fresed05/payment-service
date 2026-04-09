from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/payments"
    database_url_sync: str = "postgresql://postgres:postgres@postgres:5432/payments"
    rabbitmq_url: str = "amqp://guest:guest@rabbitmq:5672"
    api_key: str = "super-secret-api-key"
    webhook_max_retries: int = 3
    webhook_base_delay: int = 1
    outbox_poll_interval: int = 1


settings = Settings()
