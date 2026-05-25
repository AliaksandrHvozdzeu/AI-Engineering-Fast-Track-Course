"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from config.settings import AppSettings


@pytest.fixture()
def app_settings() -> AppSettings:
    """Return deterministic application settings for tests."""

    return AppSettings(
        ollama_base_url="http://localhost:11434",
        ollama_chat_model="qwen2.5:7b",
        ollama_embed_model="nomic-embed-text",
        ollama_auto_pull_models=True,
        admin_notification_mode="log",
        admin_email_to=None,
        admin_email_from=None,
        smtp_host=None,
        smtp_port=25,
        langgraph_checkpoint_db_path="data/sqlite/langgraph_checkpoints.db",
        mcp_reservations_file_path="data/mcp/reservations.txt",
        chroma_persist_dir="data/chroma",
        sqlite_db_path="data/sqlite/test.db",
        kb_source_dir="data/kb",
        top_k_results=3,
        log_level="DEBUG",
    )
