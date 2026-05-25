"""Logging configuration helpers."""

from __future__ import annotations

import logging


def configure_logging(log_level: str) -> None:
    """Configure application logging once for CLI usage.

    Args:
        log_level: Desired root log level such as ``INFO`` or ``DEBUG``.
    """

    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
