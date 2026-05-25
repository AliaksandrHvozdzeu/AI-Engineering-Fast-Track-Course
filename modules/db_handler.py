"""SQLite data-access utilities for dynamic reservation data."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Generator, Literal
from uuid import uuid4


ReservationStatus = Literal["pending_approval", "approved", "rejected"]
AdminDecision = Literal["approve", "reject"]


@dataclass(slots=True, frozen=True)
class ReservationRequestRecord:
    """Stored reservation approval request."""

    request_id: str
    thread_id: str
    customer_name: str
    service_name: str
    reservation_date: str
    reservation_time: str
    party_size: int
    user_message: str
    status: ReservationStatus
    admin_notification_id: str | None
    admin_comment: str | None
    created_at: str
    updated_at: str


class ReservationNotFoundError(LookupError):
    """Raised when a reservation request cannot be found."""


@dataclass(slots=True)
class ReservationRepository:
    """SQLite repository for reservation approval requests."""

    database_path: Path

    def initialize_schema(self) -> None:
        """Create the reservation approval table if it does not exist."""

        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reservation_requests (
                    request_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL UNIQUE,
                    customer_name TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    reservation_date TEXT NOT NULL,
                    reservation_time TEXT NOT NULL,
                    party_size INTEGER NOT NULL,
                    user_message TEXT NOT NULL,
                    status TEXT NOT NULL,
                    admin_notification_id TEXT,
                    admin_comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Yield a configured SQLite connection."""

        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def create_pending_reservation(
        self,
        *,
        thread_id: str,
        customer_name: str,
        service_name: str,
        reservation_date: str,
        reservation_time: str,
        party_size: int,
        user_message: str,
    ) -> ReservationRequestRecord:
        """Persist a reservation request awaiting human approval."""

        now = self._utcnow()
        request_id = f"REQ-{uuid4().hex[:12].upper()}"

        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO reservation_requests (
                    request_id,
                    thread_id,
                    customer_name,
                    service_name,
                    reservation_date,
                    reservation_time,
                    party_size,
                    user_message,
                    status,
                    admin_notification_id,
                    admin_comment,
                    created_at,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    thread_id,
                    customer_name,
                    service_name,
                    reservation_date,
                    reservation_time,
                    party_size,
                    user_message,
                    "pending_approval",
                    None,
                    None,
                    now,
                    now,
                ),
            )

        return self.get_reservation_request(request_id)

    def set_admin_notification(
        self,
        request_id: str,
        notification_id: str,
    ) -> ReservationRequestRecord:
        """Attach the generated admin notification metadata to a request."""

        self._execute_update(
            """
            UPDATE reservation_requests
            SET admin_notification_id = ?, updated_at = ?
            WHERE request_id = ?
            """,
            (notification_id, self._utcnow(), request_id),
        )
        return self.get_reservation_request(request_id)

    def apply_admin_decision(
        self,
        request_id: str,
        *,
        decision: AdminDecision,
        admin_comment: str = "",
    ) -> ReservationRequestRecord:
        """Update a reservation request after an approval or rejection."""

        status: ReservationStatus = "approved" if decision == "approve" else "rejected"
        self._execute_update(
            """
            UPDATE reservation_requests
            SET status = ?, admin_comment = ?, updated_at = ?
            WHERE request_id = ?
            """,
            (status, admin_comment, self._utcnow(), request_id),
        )
        return self.get_reservation_request(request_id)

    def get_reservation_request(self, request_id: str) -> ReservationRequestRecord:
        """Return a single reservation approval request."""

        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    request_id,
                    thread_id,
                    customer_name,
                    service_name,
                    reservation_date,
                    reservation_time,
                    party_size,
                    user_message,
                    status,
                    admin_notification_id,
                    admin_comment,
                    created_at,
                    updated_at
                FROM reservation_requests
                WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()

        if row is None:
            raise ReservationNotFoundError(
                f"Reservation request was not found: {request_id}"
            )

        return self._row_to_record(row)

    def get_request_by_thread(self, thread_id: str) -> ReservationRequestRecord:
        """Return a reservation request by its workflow thread identifier."""

        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    request_id,
                    thread_id,
                    customer_name,
                    service_name,
                    reservation_date,
                    reservation_time,
                    party_size,
                    user_message,
                    status,
                    admin_notification_id,
                    admin_comment,
                    created_at,
                    updated_at
                FROM reservation_requests
                WHERE thread_id = ?
                """,
                (thread_id,),
            ).fetchone()

        if row is None:
            raise ReservationNotFoundError(
                f"Reservation request was not found for thread: {thread_id}"
            )

        return self._row_to_record(row)

    def _execute_update(self, query: str, params: tuple[object, ...]) -> None:
        """Execute an update statement and ensure a row was affected."""

        with self.connection() as conn:
            cursor = conn.execute(query, params)

        if cursor.rowcount == 0:
            raise ReservationNotFoundError("Reservation request update affected 0 rows.")

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ReservationRequestRecord:
        """Convert a SQLite row into a strongly typed record."""

        return ReservationRequestRecord(
            request_id=row["request_id"],
            thread_id=row["thread_id"],
            customer_name=row["customer_name"],
            service_name=row["service_name"],
            reservation_date=row["reservation_date"],
            reservation_time=row["reservation_time"],
            party_size=row["party_size"],
            user_message=row["user_message"],
            status=row["status"],
            admin_notification_id=row["admin_notification_id"],
            admin_comment=row["admin_comment"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _utcnow() -> str:
        """Return a UTC timestamp suitable for persistent records."""

        return datetime.now(UTC).isoformat()
