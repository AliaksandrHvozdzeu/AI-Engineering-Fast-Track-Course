"""Tests for administrator notification delivery."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from modules.admin_notification import (
    AdminNotificationService,
    AdminReservationRequest,
)


@pytest.fixture()
def admin_request() -> AdminReservationRequest:
    """Return a representative admin approval payload."""

    return AdminReservationRequest(
        reservation_request_id="REQ-123456",
        customer_name="Ivan Petrov",
        service_name="Dinner reservation",
        reservation_date="2026-05-31",
        reservation_time="19:00",
        party_size=4,
        user_message="Please reserve a table for four guests.",
    )


def test_notify_admin_returns_log_delivery_metadata(
    admin_request: AdminReservationRequest,
) -> None:
    """Log mode should succeed without external services."""

    service = AdminNotificationService(mode="log")

    result = service.notify_admin(admin_request)

    assert result.channel == "log"
    assert result.delivered is True
    assert result.notification_id.startswith("ADMIN-")


def test_notify_admin_uses_smtp_in_email_mode(
    admin_request: AdminReservationRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Email mode should route messages through SMTP."""

    smtp_mock = Mock()
    smtp_client = Mock()
    smtp_client.__enter__ = Mock(return_value=smtp_mock)
    smtp_client.__exit__ = Mock(return_value=None)
    smtp_factory = Mock(return_value=smtp_client)
    monkeypatch.setattr("modules.admin_notification.smtplib.SMTP", smtp_factory)

    service = AdminNotificationService(
        mode="email",
        admin_email_to="admin@example.com",
        admin_email_from="bot@example.com",
        smtp_host="localhost",
        smtp_port=2525,
    )

    result = service.notify_admin(admin_request)

    assert result.channel == "email"
    assert result.delivered is True
    smtp_factory.assert_called_once_with("localhost", 2525, timeout=30)
    smtp_mock.send_message.assert_called_once()
