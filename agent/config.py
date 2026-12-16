"""Settings, read from the environment. Nothing here may reach the model."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(protected_namespaces=())

    model_provider: str = "anthropic"
    model_name: str = "claude-opus-5-5"
    # Only for MODEL_PROVIDER=ollama. host.docker.internal is the machine running Docker.
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_num_ctx: int = 32_768
    # How hard the model thinks when answering in a chat, where someone is waiting. OpenAI models
    # only: low, medium or high. Empty uses the model's default.
    nova_chat_effort: str = "low"

    # ClickHouse, as the read-only user: every query Nova runs goes through it.
    clickhouse_host: str = "localhost"
    clickhouse_port: int = 18123
    clickhouse_user: str = "nova_ro"
    clickhouse_password: str = ""
    clickhouse_secure: bool = False

    nova_db_path: str = "data/nova.db"
    nova_skills_dir: str = "skills"
    nova_ui_origin: str = "http://localhost:13000"

    nova_query_timeout_seconds: int = 30
    nova_max_rows: int = 5_000  # the most rows a chart or query returns
    nova_max_steps: int = 80
    nova_max_tokens: int = 1_500_000
    nova_max_wall_seconds: float = 600
    nova_max_sql_queries: int = 80
    nova_chart_repair_rounds: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
