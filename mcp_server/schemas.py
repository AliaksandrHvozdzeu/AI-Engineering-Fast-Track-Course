"""Pydantic schemas for the reservation write MCP server."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mcp_server.validation import (
    normalize_pipe_safe_text,
    validate_car_number,
    validate_reservation_period,
)


class WriteReservationRequest(BaseModel):
    """Validated payload accepted by the ``write_reservation`` MCP tool."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    car_number: str = Field(min_length=4, max_length=16)
    reservation_period: str = Field(min_length=3, max_length=120)
    approval_time: str = Field(min_length=10, max_length=40)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Normalize and validate the reservation owner's name."""

        normalized = normalize_pipe_safe_text(value)
        if len(normalized) < 2:
            raise ValueError("Name must contain at least two visible characters.")
        return normalized

    @field_validator("car_number")
    @classmethod
    def validate_car_number_field(cls, value: str) -> str:
        """Validate and normalize the car number."""

        return validate_car_number(value)

    @field_validator("reservation_period")
    @classmethod
    def validate_reservation_period_field(cls, value: str) -> str:
        """Validate and normalize the reservation period string."""

        return validate_reservation_period(value)

    @field_validator("approval_time")
    @classmethod
    def validate_approval_time(cls, value: str) -> str:
        """Ensure approval time is a valid ISO-8601 datetime string."""

        normalized = normalize_pipe_safe_text(value)
        datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        return normalized


class WriteReservationResponse(BaseModel):
    """Structured response returned by the ``write_reservation`` MCP tool."""

    success: bool
    appended_line: str
    file_path: str
