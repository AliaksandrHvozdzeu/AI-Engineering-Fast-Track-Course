"""Tests for the CLI entrypoint."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from config.settings import AppSettings
import main as app_main


def _build_cli_settings(tmp_path: Path) -> AppSettings:
    """Create deterministic settings for CLI tests."""

    return AppSettings(
        ollama_base_url="http://localhost:11434",
        ollama_chat_model="qwen2.5:7b",
        ollama_embed_model="nomic-embed-text",
        ollama_auto_pull_models=False,
        admin_notification_mode="log",
        admin_email_to=None,
        admin_email_from=None,
        smtp_host=None,
        smtp_port=25,
        langgraph_checkpoint_db_path=str(tmp_path / "checkpoints.db"),
        mcp_reservations_file_path=str(tmp_path / "reservations.txt"),
        chroma_persist_dir="data/chroma",
        sqlite_db_path=str(tmp_path / "reservations.db"),
        kb_source_dir="data/kb",
        top_k_results=3,
        log_level="DEBUG",
    )


def test_run_cli_submit_creates_pending_request(
    tmp_path: Path,
    capsys,
) -> None:
    """The submit command should create a pending reservation request."""

    settings = _build_cli_settings(tmp_path)
    args = Namespace(
        command="submit",
        thread_id="cli-thread-submit",
        name="Ivan Petrov",
        car_number="AB1234CD",
        service="Dinner reservation",
        date="2026-06-05",
        time="19:00",
        party_size=4,
        message="Please reserve a table for four guests.",
    )

    exit_code = app_main.run_cli(args, settings)
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "pending administrator approval" in output.lower()
    assert "Workflow status: pending_approval" in output
    assert "Approval status: pending" in output
    assert "Thread ID: cli-thread-submit" in output


def test_run_cli_approve_and_status_report_final_state(
    tmp_path: Path,
    capsys,
) -> None:
    """Approve and status commands should work across separate CLI invocations."""

    settings = _build_cli_settings(tmp_path)

    submit_args = Namespace(
        command="submit",
        thread_id="cli-thread-approve",
        name="Mina Lee",
        car_number="ZX9001AA",
        service="Private room",
        date="2026-06-06",
        time="20:00",
        party_size=8,
        message="Need a private room for an evening booking.",
    )
    approve_args = Namespace(
        command="approve",
        thread_id="cli-thread-approve",
        comment="Approved by CLI test.",
    )
    status_args = Namespace(
        command="status",
        thread_id="cli-thread-approve",
    )

    app_main.run_cli(submit_args, settings)
    capsys.readouterr()

    approve_exit_code = app_main.run_cli(approve_args, settings)
    approve_output = capsys.readouterr().out

    status_exit_code = app_main.run_cli(status_args, settings)
    status_output = capsys.readouterr().out

    assert approve_exit_code == 0
    assert "Workflow status: written_to_file" in approve_output
    assert "MCP write status: succeeded" in approve_output
    assert "Admin comment: Approved by CLI test." in approve_output
    assert status_exit_code == 0
    assert "Workflow status: written_to_file" in status_output
    assert "Thread ID: cli-thread-approve" in status_output
    assert "Car number: ZX9001AA" in status_output
    assert Path(settings.mcp_reservations_file_full_path).exists()


def test_run_cli_submit_blocks_sensitive_financial_data(
    tmp_path: Path,
    capsys,
) -> None:
    """Blocked sensitive input should not create a reservation request."""

    settings = _build_cli_settings(tmp_path)
    args = Namespace(
        command="submit",
        thread_id="cli-thread-blocked",
        name="Ivan Petrov",
        car_number="AB1234CD",
        service="Dinner reservation",
        date="2026-06-05",
        time="19:00",
        party_size=4,
        message="Use card 4111 1111 1111 1111 and cvv 123.",
    )

    exit_code = app_main.run_cli(args, settings)
    output = capsys.readouterr().out

    assert exit_code == 1
    assert "Status: blocked_by_guardrails" in output
    assert "contains sensitive financial or authentication data" in output.lower()


def test_run_cli_ask_returns_rag_response(tmp_path: Path, capsys) -> None:
    """The ask command should route through the RAG/information branch."""

    settings = _build_cli_settings(tmp_path)
    args = Namespace(
        command="ask",
        thread_id="cli-thread-ask",
        message="What is your cancellation policy?",
    )

    exit_code = app_main.run_cli(args, settings)
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Relevant local knowledge:" in output
    assert "Workflow status: rag_answered" in output
