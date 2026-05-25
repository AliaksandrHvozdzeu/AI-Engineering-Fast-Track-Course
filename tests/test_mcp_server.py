"""Tests for the MCP reservation write tool."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_server.reservation_writer import ReservationWriter
from mcp_server.server import create_mcp_server


def test_write_reservation_tool_appends_file_content(tmp_path: Path) -> None:
    """A mocked AI-client tool call should append the formatted reservation line."""

    reservations_file = tmp_path / "reservations.txt"
    server = create_mcp_server(
        writer=ReservationWriter(reservations_file_path=reservations_file)
    )

    _, structured_result = asyncio.run(
        server.call_tool(
            "write_reservation",
            {
                "name": "Ivan Petrov",
                "car_number": "AB1234CD",
                "reservation_period": "2026-06-01 10:00 - 2026-06-01 12:00",
                "approval_time": "2026-06-01T09:30:00",
            },
        )
    )

    assert structured_result["success"] is True
    assert reservations_file.read_text(encoding="utf-8").splitlines() == [
        structured_result["appended_line"]
    ]


def test_write_reservation_tool_is_discoverable_via_mcp_listing(
    tmp_path: Path,
) -> None:
    """The MCP server should expose the write tool to AI clients."""

    reservations_file = tmp_path / "reservations.txt"
    server = create_mcp_server(
        writer=ReservationWriter(reservations_file_path=reservations_file)
    )

    tools = asyncio.run(server.list_tools())

    assert len(tools) == 1
    assert tools[0].name == "write_reservation"
    assert "Append a confirmed reservation record" in tools[0].description


def test_write_reservation_tool_rejects_invalid_car_number(tmp_path: Path) -> None:
    """Invalid plate-like values should be rejected by the MCP tool."""

    reservations_file = tmp_path / "reservations.txt"
    server = create_mcp_server(
        writer=ReservationWriter(reservations_file_path=reservations_file)
    )

    with pytest.raises(ToolError):
        asyncio.run(
            server.call_tool(
                "write_reservation",
                {
                    "name": "Ivan Petrov",
                    "car_number": "bad plate !!!",
                    "reservation_period": "2026-06-01 10:00 - 2026-06-01 12:00",
                    "approval_time": "2026-06-01T09:30:00",
                },
            )
        )
    assert not reservations_file.exists()


def test_write_reservation_tool_rejects_pipe_injection(tmp_path: Path) -> None:
    """Pipe characters should be rejected to protect the file format."""

    reservations_file = tmp_path / "reservations.txt"
    server = create_mcp_server(
        writer=ReservationWriter(reservations_file_path=reservations_file)
    )

    with pytest.raises(ToolError):
        asyncio.run(
            server.call_tool(
                "write_reservation",
                {
                    "name": "Ivan | Petrov",
                    "car_number": "AB1234CD",
                    "reservation_period": "2026-06-01 10:00 - 2026-06-01 12:00",
                    "approval_time": "2026-06-01T09:30:00",
                },
            )
        )

    assert not reservations_file.exists()
