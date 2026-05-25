"""MCP server exposing a confirmed reservation write tool."""

from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from config.settings import get_settings
from mcp_server.reservation_writer import ReservationWriter
from mcp_server.schemas import WriteReservationRequest, WriteReservationResponse


def create_mcp_server(
    writer: ReservationWriter | None = None,
) -> FastMCP:
    """Create and configure the reservation write MCP server."""

    settings = get_settings()
    active_writer = writer or ReservationWriter(
        reservations_file_path=Path(settings.mcp_reservations_file_full_path)
    )
    server = FastMCP(
        name="reservation-writer-mcp",
        instructions=(
            "Write only confirmed reservations to the append-only reservation file."
        ),
    )

    @server.tool(
        name="write_reservation",
        description=(
            "Append a confirmed reservation record to reservations.txt in the format "
            "'Name | Car Number | Reservation Period | Approval Time'."
        ),
        structured_output=True,
    )
    def write_reservation(
        name: str,
        car_number: str,
        reservation_period: str,
        approval_time: str,
    ) -> WriteReservationResponse:
        """Validate and persist a confirmed reservation line."""

        request = WriteReservationRequest(
            name=name,
            car_number=car_number,
            reservation_period=reservation_period,
            approval_time=approval_time,
        )
        return active_writer.write_reservation(request)

    return server


def main() -> None:
    """Run the MCP server over stdio for local AI-client integration."""

    server = create_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
