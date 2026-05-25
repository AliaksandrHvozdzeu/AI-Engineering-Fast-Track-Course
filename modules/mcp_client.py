"""Adapters for invoking the local MCP reservation writer."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Callable

from mcp.server.fastmcp import FastMCP

from mcp_server.schemas import WriteReservationResponse
from mcp_server.server import create_mcp_server


class McpInvocationError(RuntimeError):
    """Raised when the reservation MCP tool cannot be invoked successfully."""


@dataclass(slots=True)
class ReservationMcpClient:
    """Thin client for calling the local ``write_reservation`` MCP tool."""

    server_factory: Callable[[], FastMCP] = field(default=create_mcp_server)

    def write_reservation(
        self,
        *,
        name: str,
        car_number: str,
        reservation_period: str,
        approval_time: str,
    ) -> WriteReservationResponse:
        """Call the local MCP tool and return its structured response."""

        try:
            server = self.server_factory()
            _, structured_result = asyncio.run(
                server.call_tool(
                    "write_reservation",
                    {
                        "name": name,
                        "car_number": car_number,
                        "reservation_period": reservation_period,
                        "approval_time": approval_time,
                    },
                )
            )
        except Exception as exc:  # pragma: no cover - validated through tests
            raise McpInvocationError(
                "The MCP reservation writer could not be reached or returned an error."
            ) from exc

        return WriteReservationResponse.model_validate(structured_result)
