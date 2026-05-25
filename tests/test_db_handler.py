"""Tests for SQLite reservation approval persistence."""

from __future__ import annotations

from pathlib import Path

from modules.db_handler import ReservationRepository


def test_create_pending_reservation_persists_request(tmp_path: Path) -> None:
    """A pending reservation should be stored and retrievable."""

    repository = ReservationRepository(database_path=tmp_path / "reservations.db")
    repository.initialize_schema()

    record = repository.create_pending_reservation(
        thread_id="thread-1",
        customer_name="Ivan Petrov",
        service_name="Dinner reservation",
        reservation_date="2026-05-31",
        reservation_time="19:00",
        party_size=4,
        user_message="Book a table for four.",
    )

    fetched = repository.get_reservation_request(record.request_id)

    assert fetched.request_id == record.request_id
    assert fetched.status == "pending_approval"
    assert fetched.customer_name == "Ivan Petrov"


def test_apply_admin_decision_updates_status_and_comment(tmp_path: Path) -> None:
    """Approval decisions should update the stored reservation record."""

    repository = ReservationRepository(database_path=tmp_path / "reservations.db")
    repository.initialize_schema()
    record = repository.create_pending_reservation(
        thread_id="thread-2",
        customer_name="Mina Lee",
        service_name="Private room",
        reservation_date="2026-06-01",
        reservation_time="20:00",
        party_size=8,
        user_message="Need a private room for a team dinner.",
    )

    updated = repository.apply_admin_decision(
        record.request_id,
        decision="approve",
        admin_comment="Approved by supervisor.",
    )

    assert updated.status == "approved"
    assert updated.admin_comment == "Approved by supervisor."
