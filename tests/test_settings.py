"""Tests for application settings."""

from __future__ import annotations

from pathlib import Path

from config.settings import AppSettings, PROJECT_ROOT


def test_settings_resolve_chroma_path_relative_to_project_root() -> None:
    """Relative Chroma paths should resolve from the project root."""

    settings = AppSettings(chroma_persist_dir="data/chroma")

    assert settings.chroma_persist_path == PROJECT_ROOT / "data/chroma"


def test_settings_resolve_sqlite_path_relative_to_project_root() -> None:
    """Relative SQLite paths should resolve from the project root."""

    settings = AppSettings(sqlite_db_path="data/sqlite/reservations.db")

    assert settings.sqlite_db_full_path == PROJECT_ROOT / "data/sqlite/reservations.db"


def test_settings_resolve_kb_path_relative_to_project_root() -> None:
    """Relative knowledge-base paths should resolve from the project root."""

    settings = AppSettings(kb_source_dir="data/kb")

    assert settings.kb_source_path == Path(PROJECT_ROOT / "data/kb")


def test_settings_resolve_checkpoint_db_relative_to_project_root() -> None:
    """Relative LangGraph checkpoint paths should resolve from the project root."""

    settings = AppSettings(
        langgraph_checkpoint_db_path="data/sqlite/langgraph_checkpoints.db"
    )

    assert settings.langgraph_checkpoint_db_full_path == (
        PROJECT_ROOT / "data/sqlite/langgraph_checkpoints.db"
    )


def test_settings_resolve_mcp_reservations_file_relative_to_project_root() -> None:
    """Relative MCP reservation file paths should resolve from the project root."""

    settings = AppSettings(mcp_reservations_file_path="data/mcp/reservations.txt")

    assert settings.mcp_reservations_file_full_path == (
        PROJECT_ROOT / "data/mcp/reservations.txt"
    )
