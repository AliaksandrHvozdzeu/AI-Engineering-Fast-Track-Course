"""Validation helpers for the reservation write MCP server."""

from __future__ import annotations

import re


CAR_NUMBER_PATTERN = re.compile(
    r"^(?:[A-Z]{1,3}-?\d{1,4}[A-Z]{0,3}|\d{1,4}[A-Z]{1,3}-?\d{1,4}|[A-Z0-9]{5,12})$"
)


def normalize_pipe_safe_text(value: str) -> str:
    """Normalize whitespace and reject formatting-breaking characters."""

    normalized = " ".join(value.split())
    if not normalized:
        raise ValueError("Value must not be empty.")
    if "|" in normalized:
        raise ValueError("Value must not contain the pipe character '|'.")
    if "\n" in normalized or "\r" in normalized:
        raise ValueError("Value must be a single line.")
    return normalized


def validate_car_number(value: str) -> str:
    """Validate and normalize a car number using a conservative regex."""

    normalized = normalize_pipe_safe_text(value).upper().replace(" ", "")
    if not CAR_NUMBER_PATTERN.fullmatch(normalized):
        raise ValueError(
            "Car number format is invalid. Expected an alphanumeric plate-like value."
        )
    return normalized


def validate_reservation_period(value: str) -> str:
    """Validate the reservation period as a single printable range string."""

    normalized = normalize_pipe_safe_text(value)
    if len(normalized) < 5:
        raise ValueError("Reservation period is too short.")
    if " to " not in normalized and " - " not in normalized:
        raise ValueError(
            "Reservation period must contain a visible range separator such as ' - ' or ' to '."
        )
    return normalized
