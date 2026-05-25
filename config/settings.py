"""Application settings for the local RAG reservation chatbot."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent


class AppSettings(BaseSettings):
    """Typed application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    ollama_base_url: str = Field(
        default="http://localhost:11434",
        description="Base URL for the local Ollama server.",
    )
    ollama_chat_model: str = Field(
        default="llama3.1:8b",
        description="Chat-capable local model served by Ollama.",
    )
    ollama_embed_model: str = Field(
        default="nomic-embed-text",
        description="Embedding model served by Ollama.",
    )
    ollama_auto_pull_models: bool = Field(
        default=True,
        description="Automatically pull missing Ollama models during startup.",
    )
    admin_notification_mode: str = Field(
        default="log",
        description="Admin notification transport. Supported values: log, email.",
    )
    admin_email_to: str | None = Field(
        default=None,
        description="Optional administrator recipient email address.",
    )
    admin_email_from: str | None = Field(
        default=None,
        description="Optional sender email address for admin notifications.",
    )
    smtp_host: str | None = Field(
        default=None,
        description="Optional SMTP host for email-based admin notifications.",
    )
    smtp_port: int = Field(
        default=25,
        ge=1,
        le=65535,
        description="SMTP port used for admin notification delivery.",
    )
    langgraph_checkpoint_db_path: str = Field(
        default="data/sqlite/langgraph_checkpoints.db",
        description="Relative path to the SQLite-backed LangGraph checkpoint store.",
    )
    mcp_reservations_file_path: str = Field(
        default="data/mcp/reservations.txt",
        description="Relative path to the MCP reservation append-only text file.",
    )
    chroma_persist_dir: str = Field(
        default="data/chroma",
        description="Relative path to the persistent Chroma store.",
    )
    sqlite_db_path: str = Field(
        default="data/sqlite/reservations.db",
        description="Relative path to the SQLite database file.",
    )
    kb_source_dir: str = Field(
        default="data/kb",
        description="Relative path to static knowledge-base documents.",
    )
    top_k_results: int = Field(
        default=4,
        ge=1,
        le=20,
        description="Maximum number of retrieved chunks for RAG context.",
    )
    log_level: str = Field(
        default="INFO",
        description="Application log level.",
    )

    @property
    def chroma_persist_path(self) -> Path:
        """Return the absolute Chroma persistence path."""

        return PROJECT_ROOT / self.chroma_persist_dir

    @property
    def sqlite_db_full_path(self) -> Path:
        """Return the absolute SQLite database path."""

        return PROJECT_ROOT / self.sqlite_db_path

    @property
    def kb_source_path(self) -> Path:
        """Return the absolute knowledge base directory path."""

        return PROJECT_ROOT / self.kb_source_dir

    @property
    def langgraph_checkpoint_db_full_path(self) -> Path:
        """Return the absolute LangGraph checkpoint SQLite database path."""

        return PROJECT_ROOT / self.langgraph_checkpoint_db_path

    @property
    def mcp_reservations_file_full_path(self) -> Path:
        """Return the absolute MCP reservations text file path."""

        return PROJECT_ROOT / self.mcp_reservations_file_path


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return a cached application settings instance."""

    return AppSettings()
