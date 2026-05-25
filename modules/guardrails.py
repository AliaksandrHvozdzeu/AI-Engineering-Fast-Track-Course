"""Input sanitization and output safety helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


RedactionCategory = Literal["email", "phone", "payment_card"]

EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?\d[\d().\-\s]{8,}\d)(?!\d)"
)
PAYMENT_CARD_PATTERN = re.compile(
    r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"
)
SENSITIVE_CREDENTIAL_PATTERN = re.compile(
    r"(?i)\b(?:cvv|cvc|pin|password|passcode)\b(?:\s*[:=]?\s*\S+)?"
)


@dataclass(slots=True, frozen=True)
class SanitizationResult:
    """Result of sanitizing a single free-text field."""

    sanitized_text: str
    redacted_categories: tuple[RedactionCategory, ...]
    blocked: bool
    block_reason: str | None = None


@dataclass(slots=True, frozen=True)
class ReservationGuardrailResult:
    """Sanitized reservation payload ready for persistence or rejection."""

    customer_name: str
    service_name: str
    user_message: str
    redacted_categories: tuple[RedactionCategory, ...]
    blocked: bool
    block_reason: str | None = None


def sanitize_free_text(text: str) -> SanitizationResult:
    """Sanitize free text by redacting common PII patterns.

    Email addresses and phone numbers are redacted before persistence.
    Payment cards and authentication data trigger a hard block so the request
    is not stored or forwarded for review.
    """

    normalized_text = normalize_text(text)
    redacted_categories: list[RedactionCategory] = []

    sanitized_text, email_count = EMAIL_PATTERN.subn("[REDACTED_EMAIL]", normalized_text)
    if email_count:
        redacted_categories.append("email")

    phone_redaction_count = 0

    def replace_phone(match: re.Match[str]) -> str:
        nonlocal phone_redaction_count
        candidate = match.group(0)
        digits_only = re.sub(r"\D", "", candidate)
        if _looks_like_phone_number(digits_only):
            phone_redaction_count += 1
            return "[REDACTED_PHONE]"
        return candidate

    sanitized_text = PHONE_PATTERN.sub(replace_phone, sanitized_text)
    if phone_redaction_count:
        redacted_categories.append("phone")

    payment_card_detected = False

    def replace_payment_card(match: re.Match[str]) -> str:
        nonlocal payment_card_detected
        candidate = match.group(0)
        digits_only = re.sub(r"\D", "", candidate)
        if _looks_like_payment_card(digits_only):
            payment_card_detected = True
            return "[REDACTED_PAYMENT_CARD]"
        return candidate

    sanitized_text = PAYMENT_CARD_PATTERN.sub(replace_payment_card, sanitized_text)
    if payment_card_detected:
        redacted_categories.append("payment_card")

    credential_detected = bool(SENSITIVE_CREDENTIAL_PATTERN.search(normalized_text))
    blocked = payment_card_detected or credential_detected
    block_reason = None
    if blocked:
        block_reason = (
            "The reservation request contains payment or authentication data. "
            "Remove card numbers, CVV/PIN values, or passwords and resubmit."
        )

    return SanitizationResult(
        sanitized_text=sanitized_text,
        redacted_categories=tuple(redacted_categories),
        blocked=blocked,
        block_reason=block_reason,
    )


def sanitize_reservation_payload(
    *,
    customer_name: str,
    service_name: str,
    user_message: str,
) -> ReservationGuardrailResult:
    """Sanitize a reservation payload before persistence or admin review."""

    sanitized_name = normalize_text(customer_name)
    sanitized_service = sanitize_free_text(service_name)
    sanitized_message = sanitize_free_text(user_message)

    redacted_categories = tuple(
        dict.fromkeys(
            sanitized_service.redacted_categories + sanitized_message.redacted_categories
        )
    )
    blocked = sanitized_service.blocked or sanitized_message.blocked
    block_reason = sanitized_service.block_reason or sanitized_message.block_reason

    return ReservationGuardrailResult(
        customer_name=sanitized_name,
        service_name=sanitized_service.sanitized_text,
        user_message=sanitized_message.sanitized_text,
        redacted_categories=redacted_categories,
        blocked=blocked,
        block_reason=block_reason,
    )


def normalize_text(text: str) -> str:
    """Normalize whitespace and strip non-printable characters."""

    printable_text = "".join(
        character if character.isprintable() or character.isspace() else " "
        for character in text
    )
    return " ".join(printable_text.split())


def _looks_like_payment_card(digits_only: str) -> bool:
    """Return ``True`` when a digit sequence passes a Luhn check."""

    if not 13 <= len(digits_only) <= 19:
        return False
    return _passes_luhn_check(digits_only)


def _looks_like_phone_number(digits_only: str) -> bool:
    """Return ``True`` when a candidate resembles a phone number."""

    return 10 <= len(digits_only) <= 15


def _passes_luhn_check(number: str) -> bool:
    """Validate a payment card candidate using the Luhn checksum."""

    total = 0
    reverse_digits = number[::-1]
    for index, digit in enumerate(reverse_digits):
        value = int(digit)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0
