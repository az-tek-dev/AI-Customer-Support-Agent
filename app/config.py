from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Customer Support Agent"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_timeout_seconds: float = 45.0

    enable_embeddings: bool = False
    embedding_model: str = "text-embedding-3-small"

    retrieval_top_k: int = 5
    memory_window: int = 12
    chunk_size: int = 700
    chunk_overlap: int = 120
    max_tool_rounds: int = 4

    knowledge_dir: Path = Field(default=ROOT_DIR / "data" / "knowledge")
    index_dir: Path = Field(default=ROOT_DIR / "data" / "index")
    mock_data_dir: Path = Field(default=ROOT_DIR / "data" / "mock")
    sqlite_path: Path = Field(default=ROOT_DIR / "data" / "support.db")

    orders_api_base_url: str = ""
    orders_api_key: str = ""
    crm_api_base_url: str = ""
    crm_api_key: str = ""
    tickets_api_base_url: str = ""
    tickets_api_key: str = ""

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key.strip())

    def resolve_path(self, value: Path | str) -> Path:
        path = Path(value)
        if not path.is_absolute():
            path = ROOT_DIR / path
        return path


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.knowledge_dir = settings.resolve_path(settings.knowledge_dir)
    settings.index_dir = settings.resolve_path(settings.index_dir)
    settings.mock_data_dir = settings.resolve_path(settings.mock_data_dir)
    settings.sqlite_path = settings.resolve_path(settings.sqlite_path)
    return settings
