"""File-backed reservation writer used by the MCP tool."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import portalocker

from mcp_server.schemas import WriteReservationRequest, WriteReservationResponse


@dataclass(slots=True)
class ReservationWriter:
    """Append confirmed reservation records to an on-disk text file safely."""

    reservations_file_path: Path
    lock_timeout_seconds: float = 5.0

    def write_reservation(
        self,
        request: WriteReservationRequest,
    ) -> WriteReservationResponse:
        """Append a formatted reservation line to the target file."""

        self.reservations_file_path.parent.mkdir(parents=True, exist_ok=True)
        formatted_line = self.format_line(request)

        with portalocker.Lock(
            self.reservations_file_path,
            mode="a",
            timeout=self.lock_timeout_seconds,
            encoding="utf-8",
        ) as file_handle:
            file_handle.write(f"{formatted_line}\n")
            file_handle.flush()

        return WriteReservationResponse(
            success=True,
            appended_line=formatted_line,
            file_path=str(self.reservations_file_path),
        )

    @staticmethod
    def format_line(request: WriteReservationRequest) -> str:
        """Format a reservation into the required append-only text representation."""

        return (
            f"{request.name} | {request.car_number} | "
            f"{request.reservation_period} | {request.approval_time}"
        )
