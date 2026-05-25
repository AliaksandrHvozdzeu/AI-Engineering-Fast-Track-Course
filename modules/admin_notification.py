"""Administrator notification helpers for HITL reservation approvals."""

from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Literal
from uuid import uuid4


logger = logging.getLogger(__name__)


NotificationChannel = Literal["log", "email"]


@dataclass(slots=True, frozen=True)
class AdminReservationRequest:
    """Reservation approval payload delivered to an administrator."""

    reservation_request_id: str
    customer_name: str
    service_name: str
    reservation_date: str
    reservation_time: str
    party_size: int
    user_message: str


@dataclass(slots=True, frozen=True)
class AdminNotificationResult:
    """Metadata returned after notifying an administrator."""

    notification_id: str
    channel: NotificationChannel
    delivered: bool


@dataclass(slots=True)
class AdminNotificationService:
    """Send formal reservation approval requests to an administrator."""

    mode: NotificationChannel = "log"
    admin_email_to: str | None = None
    admin_email_from: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 25

    def build_admin_message(self, request: AdminReservationRequest) -> str:
        """Build a formal approval request for an administrator."""

        return (
            "Reservation approval required\n\n"
            f"Request ID: {request.reservation_request_id}\n"
            f"Customer: {request.customer_name}\n"
            f"Service: {request.service_name}\n"
            f"Date: {request.reservation_date}\n"
            f"Time: {request.reservation_time}\n"
            f"Party size: {request.party_size}\n\n"
            f"Original user message: {request.user_message}\n\n"
            "Action required:\n"
            "- approve\n"
            "- reject\n"
        )

    def notify_admin(
        self,
        request: AdminReservationRequest,
    ) -> AdminNotificationResult:
        """Notify the administrator using the configured delivery channel."""

        notification_id = f"ADMIN-{uuid4().hex[:12].upper()}"
        message = self.build_admin_message(request)

        if self.mode == "email":
            self._send_email_notification(message=message, subject=notification_id)
            return AdminNotificationResult(
                notification_id=notification_id,
                channel="email",
                delivered=True,
            )

        logger.info("Admin notification %s\n%s", notification_id, message)
        return AdminNotificationResult(
            notification_id=notification_id,
            channel="log",
            delivered=True,
        )

    def _send_email_notification(self, *, message: str, subject: str) -> None:
        """Send the approval request using SMTP."""

        if not self.smtp_host:
            raise ValueError("SMTP host must be configured for email notifications.")
        if not self.admin_email_to:
            raise ValueError("Recipient email must be configured for email mode.")
        if not self.admin_email_from:
            raise ValueError("Sender email must be configured for email mode.")

        email_message = EmailMessage()
        email_message["Subject"] = f"Reservation approval required: {subject}"
        email_message["From"] = self.admin_email_from
        email_message["To"] = self.admin_email_to
        email_message.set_content(message)

        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as smtp:
            smtp.send_message(email_message)
