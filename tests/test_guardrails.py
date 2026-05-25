"""Tests for reservation input guardrails."""

from __future__ import annotations

from modules.guardrails import sanitize_free_text, sanitize_reservation_payload


def test_sanitize_free_text_redacts_email_and_phone() -> None:
    """Common contact details should be redacted before persistence."""

    result = sanitize_free_text(
        "Reach me at ivan@example.com or +1 (555) 123-4567 for the reservation."
    )

    assert result.blocked is False
    assert "[REDACTED_EMAIL]" in result.sanitized_text
    assert "[REDACTED_PHONE]" in result.sanitized_text
    assert result.redacted_categories == ("email", "phone")


def test_sanitize_free_text_blocks_payment_or_authentication_data() -> None:
    """Payment cards and CVV-like data should block the request."""

    result = sanitize_free_text(
        "Use card 4111 1111 1111 1111 and cvv 123 for payment."
    )

    assert result.blocked is True
    assert result.block_reason is not None
    assert "[REDACTED_PAYMENT_CARD]" in result.sanitized_text
    assert "payment_card" in result.redacted_categories


def test_sanitize_reservation_payload_normalizes_and_redacts_free_text() -> None:
    """The reservation payload should keep business fields while sanitizing text."""

    result = sanitize_reservation_payload(
        customer_name="  Ivan   Petrov ",
        service_name=" Dinner reservation ",
        user_message="My email is ivan@example.com",
    )

    assert result.customer_name == "Ivan Petrov"
    assert result.service_name == "Dinner reservation"
    assert result.user_message == "My email is [REDACTED_EMAIL]"
    assert result.blocked is False
