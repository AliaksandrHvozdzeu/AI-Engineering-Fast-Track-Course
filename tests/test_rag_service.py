"""Tests for the reservation HITL workflow."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.admin_notification import AdminNotificationService
from modules.db_handler import ReservationNotFoundError, ReservationRepository
from modules.rag_service import (
    ReservationRequestInput,
    ReservationWorkflowService,
    reservation_workflow_context,
)


def test_submit_reservation_interrupts_and_marks_request_pending(
    tmp_path: Path,
) -> None:
    """A valid reservation should pause for administrator approval."""

    repository = ReservationRepository(database_path=tmp_path / "workflow.db")
    workflow = ReservationWorkflowService(
        repository=repository,
        admin_notifier=AdminNotificationService(mode="log"),
    )

    result = workflow.submit_reservation(
        ReservationRequestInput(
            thread_id="thread-approve",
            user_message="Reserve a table for four tomorrow at 7 PM.",
            customer_name="Ivan Petrov",
            service_name="Dinner reservation",
            reservation_date="2026-05-31",
            reservation_time="19:00",
            party_size=4,
        )
    )

    assert result["booking_status"] == "pending_approval"
    assert "__interrupt__" in result
    record = repository.get_request_by_thread("thread-approve")
    assert record.status == "pending_approval"
    assert record.admin_notification_id is not None


def test_submit_reservation_sanitizes_message_before_persistence(
    tmp_path: Path,
) -> None:
    """Redacted contact details should not be stored in SQLite."""

    repository = ReservationRepository(database_path=tmp_path / "workflow.db")
    workflow = ReservationWorkflowService(
        repository=repository,
        admin_notifier=AdminNotificationService(mode="log"),
    )

    result = workflow.submit_reservation(
        ReservationRequestInput(
            thread_id="thread-sanitized",
            user_message=(
                "Reserve a table for four guests. Contact me at "
                "ivan@example.com or +1 (555) 123-4567."
            ),
            customer_name="Ivan Petrov",
            service_name="Dinner reservation",
            reservation_date="2026-05-31",
            reservation_time="19:00",
            party_size=4,
        )
    )

    record = repository.get_request_by_thread("thread-sanitized")

    assert result["booking_status"] == "pending_approval"
    assert "email" in result["final_user_message"].lower()
    assert "[REDACTED_EMAIL]" in record.user_message
    assert "[REDACTED_PHONE]" in record.user_message


def test_submit_reservation_blocks_sensitive_financial_data(
    tmp_path: Path,
) -> None:
    """Sensitive financial data should stop the workflow before persistence."""

    repository = ReservationRepository(database_path=tmp_path / "workflow.db")
    workflow = ReservationWorkflowService(
        repository=repository,
        admin_notifier=AdminNotificationService(mode="log"),
    )

    result = workflow.submit_reservation(
        ReservationRequestInput(
            thread_id="thread-blocked",
            user_message="Use card 4111 1111 1111 1111 and cvv 123.",
            customer_name="Ivan Petrov",
            service_name="Dinner reservation",
            reservation_date="2026-05-31",
            reservation_time="19:00",
            party_size=4,
        )
    )

    assert result["booking_status"] == "draft"
    assert "sensitive" in result["final_user_message"].lower()
    assert result["guardrail_block_reason"]
    with pytest.raises(ReservationNotFoundError):
        repository.get_request_by_thread("thread-blocked")


def test_resume_after_admin_approve_updates_final_status(tmp_path: Path) -> None:
    """An approval signal should resume the workflow and confirm the booking."""

    repository = ReservationRepository(database_path=tmp_path / "workflow.db")
    workflow = ReservationWorkflowService(
        repository=repository,
        admin_notifier=AdminNotificationService(mode="log"),
    )
    workflow.submit_reservation(
        ReservationRequestInput(
            thread_id="thread-approved",
            user_message="Reserve a private room for eight guests.",
            customer_name="Mina Lee",
            service_name="Private room",
            reservation_date="2026-06-01",
            reservation_time="20:00",
            party_size=8,
        )
    )

    result = workflow.resume_after_admin_decision(
        thread_id="thread-approved",
        decision="approve",
        admin_comment="Looks good.",
    )

    assert result["booking_status"] == "approved"
    assert "approved" in result["final_user_message"].lower()
    record = repository.get_request_by_thread("thread-approved")
    assert record.status == "approved"
    assert record.admin_comment == "Looks good."


def test_resume_after_admin_reject_updates_final_status(tmp_path: Path) -> None:
    """A rejection signal should resume the workflow and deny the booking."""

    repository = ReservationRepository(database_path=tmp_path / "workflow.db")
    workflow = ReservationWorkflowService(
        repository=repository,
        admin_notifier=AdminNotificationService(mode="log"),
    )
    workflow.submit_reservation(
        ReservationRequestInput(
            thread_id="thread-rejected",
            user_message="Book a VIP service for tomorrow evening.",
            customer_name="Alex Johnson",
            service_name="VIP service",
            reservation_date="2026-06-02",
            reservation_time="18:30",
            party_size=2,
        )
    )

    result = workflow.resume_after_admin_decision(
        thread_id="thread-rejected",
        decision="reject",
        admin_comment="Capacity exceeded.",
    )

    assert result["booking_status"] == "rejected"
    assert "rejected" in result["final_user_message"].lower()
    record = repository.get_request_by_thread("thread-rejected")
    assert record.status == "rejected"
    assert record.admin_comment == "Capacity exceeded."


def test_sqlite_checkpoint_allows_resume_across_service_instances(
    tmp_path: Path,
) -> None:
    """A paused workflow should resume even from a fresh service instance."""

    reservation_db_path = tmp_path / "reservations.db"
    checkpoint_db_path = tmp_path / "checkpoints.db"
    admin_notifier = AdminNotificationService(mode="log")

    with reservation_workflow_context(
        reservation_db_path=reservation_db_path,
        checkpoint_db_path=checkpoint_db_path,
        admin_notifier=admin_notifier,
    ) as workflow:
        result = workflow.submit_reservation(
            ReservationRequestInput(
                thread_id="thread-persistent",
                user_message="Reserve a dinner table for two guests.",
                customer_name="Nina Stone",
                service_name="Dinner reservation",
                reservation_date="2026-06-03",
                reservation_time="19:30",
                party_size=2,
            )
        )

    assert result["booking_status"] == "pending_approval"
    assert "__interrupt__" in result

    with reservation_workflow_context(
        reservation_db_path=reservation_db_path,
        checkpoint_db_path=checkpoint_db_path,
        admin_notifier=admin_notifier,
    ) as workflow:
        resumed = workflow.resume_after_admin_decision(
            thread_id="thread-persistent",
            decision="approve",
            admin_comment="Approved from a fresh process.",
        )
        record = workflow.get_reservation_status("thread-persistent")

    assert resumed["booking_status"] == "approved"
    assert record.status == "approved"
    assert record.admin_comment == "Approved from a fresh process."
