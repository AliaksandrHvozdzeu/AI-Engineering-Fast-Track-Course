"""Tests for the file-backed reservation writer."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp_server.reservation_writer import ReservationWriter
from mcp_server.schemas import WriteReservationRequest


def test_format_line_matches_required_output() -> None:
    """The writer should format reservations using the required pipe-separated format."""

    request = WriteReservationRequest(
        name="Ivan Petrov",
        car_number="AB1234CD",
        reservation_period="2026-06-01 10:00 - 2026-06-01 12:00",
        approval_time="2026-06-01T09:30:00",
    )

    formatted_line = ReservationWriter.format_line(request)

    assert (
        formatted_line
        == "Ivan Petrov | AB1234CD | 2026-06-01 10:00 - 2026-06-01 12:00 | 2026-06-01T09:30:00"
    )


def test_write_reservation_handles_concurrent_appends(tmp_path: Path) -> None:
    """Concurrent writes should append complete lines without corruption."""

    reservations_file = tmp_path / "reservations.txt"
    writer = ReservationWriter(reservations_file_path=reservations_file)

    def write_one(index: int) -> str:
        response = writer.write_reservation(
            WriteReservationRequest(
                name=f"User {index}",
                car_number=f"AB12{index}CD",
                reservation_period="2026-06-01 10:00 - 2026-06-01 12:00",
                approval_time="2026-06-01T09:30:00",
            )
        )
        return response.appended_line

    with ThreadPoolExecutor(max_workers=5) as executor:
        lines = list(executor.map(write_one, range(5)))

    file_lines = reservations_file.read_text(encoding="utf-8").splitlines()

    assert len(file_lines) == 5
    assert sorted(file_lines) == sorted(lines)
