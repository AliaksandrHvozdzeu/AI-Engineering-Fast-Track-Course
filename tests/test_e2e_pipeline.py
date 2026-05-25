"""End-to-end tests for the unified reservation orchestration pipeline."""

from __future__ import annotations

from pathlib import Path

from config.settings import AppSettings
from mcp_server.reservation_writer import ReservationWriter
from mcp_server.server import create_mcp_server
from modules.admin_notification import AdminNotificationService
from modules.mcp_client import ReservationMcpClient
from modules.orchestration_service import (
    ReservationSystemInput,
    reservation_system_context,
)


def _build_e2e_settings(tmp_path: Path) -> AppSettings:
    """Create isolated settings for end-to-end pipeline tests."""

    kb_dir = tmp_path / "kb"
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / "faq.md").write_text(
        "# FAQ\n\nCancellation policy: standard bookings can be canceled up to 24 hours in advance.\n",
        encoding="utf-8",
    )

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
        mcp_reservations_file_path=str(tmp_path / "data" / "mcp" / "reservations.txt"),
        chroma_persist_dir="data/chroma",
        sqlite_db_path=str(tmp_path / "reservations.db"),
        kb_source_dir=str(kb_dir),
        top_k_results=3,
        log_level="DEBUG",
    )


def test_e2e_request_interrupt_approve_and_write_to_file(tmp_path: Path) -> None:
    """A reservation should pause, resume on approval, and append to the MCP file."""

    settings = _build_e2e_settings(tmp_path)
    admin_notifier = AdminNotificationService(mode="log")
    mcp_client = ReservationMcpClient(
        server_factory=lambda: create_mcp_server(
            writer=ReservationWriter(settings.mcp_reservations_file_full_path)
        )
    )

    with reservation_system_context(
        settings=settings,
        admin_notifier=admin_notifier,
        mcp_client=mcp_client,
    ) as orchestrator:
        paused = orchestrator.process_user_request(
            ReservationSystemInput(
                thread_id="e2e-approved",
                user_message="Please reserve a private room for my car-based arrival.",
                customer_name="Ivan Petrov",
                car_number="AB1234CD",
                service_name="Private room",
                reservation_date="2026-06-10",
                reservation_time="18:30",
                party_size=4,
            )
        )

    assert paused["workflow_status"] == "pending_approval"
    assert paused["approval_status"] == "pending"
    assert "__interrupt__" in paused

    with reservation_system_context(
        settings=settings,
        admin_notifier=admin_notifier,
        mcp_client=mcp_client,
    ) as orchestrator:
        completed = orchestrator.resume_after_admin_decision(
            thread_id="e2e-approved",
            decision="approve",
            admin_comment="Approved by integration test.",
            approval_time="2026-06-10T17:45:00",
        )
        state = orchestrator.get_state("e2e-approved")

    expected_line = (
        "Ivan Petrov | AB1234CD | 2026-06-10 18:30 - 2026-06-10 20:30 | "
        "2026-06-10T17:45:00"
    )
    written_lines = settings.mcp_reservations_file_full_path.read_text(
        encoding="utf-8"
    ).splitlines()

    assert completed["workflow_status"] == "written_to_file"
    assert completed["mcp_write_status"] == "succeeded"
    assert state["approval_status"] == "approved"
    assert state["mcp_write_status"] == "succeeded"
    assert expected_line in written_lines


def test_e2e_approval_survives_when_mcp_write_fails(tmp_path: Path) -> None:
    """The workflow should degrade gracefully if the MCP writer is unavailable."""

    settings = _build_e2e_settings(tmp_path)
    admin_notifier = AdminNotificationService(mode="log")

    def failing_server_factory():
        raise RuntimeError("MCP server unavailable")

    failing_mcp_client = ReservationMcpClient(server_factory=failing_server_factory)

    with reservation_system_context(
        settings=settings,
        admin_notifier=admin_notifier,
        mcp_client=failing_mcp_client,
    ) as orchestrator:
        orchestrator.process_user_request(
            ReservationSystemInput(
                thread_id="e2e-mcp-failure",
                user_message="Please reserve a dinner slot.",
                customer_name="Mina Lee",
                car_number="ZX9001AA",
                service_name="Dinner reservation",
                reservation_date="2026-06-11",
                reservation_time="19:00",
                party_size=2,
            )
        )

    with reservation_system_context(
        settings=settings,
        admin_notifier=admin_notifier,
        mcp_client=failing_mcp_client,
    ) as orchestrator:
        result = orchestrator.resume_after_admin_decision(
            thread_id="e2e-mcp-failure",
            decision="approve",
            admin_comment="Approved even though MCP is down.",
            approval_time="2026-06-11T18:00:00",
        )
        state = orchestrator.get_state("e2e-mcp-failure")

    assert result["workflow_status"] == "write_failed"
    assert state["approval_status"] == "approved"
    assert state["mcp_write_status"] == "failed"
    assert "approved" in result["final_user_message"].lower()
    assert not settings.mcp_reservations_file_full_path.exists()
