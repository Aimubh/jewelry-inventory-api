from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str
    port: int = 8000
    bulk_worker_count: int = 5
    rate_limit_rps: int = 10


settings = Settings()
