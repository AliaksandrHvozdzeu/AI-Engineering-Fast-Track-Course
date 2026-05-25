"""Application entrypoint for the local RAG reservation chatbot."""

from __future__ import annotations

import argparse
import logging
from typing import Literal
from uuid import uuid4

from config.logging_config import configure_logging
from config.settings import AppSettings, get_settings
from mcp_server.reservation_writer import ReservationWriter
from mcp_server.server import create_mcp_server
from modules.admin_notification import AdminNotificationService
from modules.db_handler import ReservationNotFoundError
from modules.mcp_client import ReservationMcpClient
from modules.ollama_client import (
    OllamaClient,
    OllamaConnectionError,
    OllamaModelError,
)
from modules.orchestration_service import (
    ReservationSystemInput,
    reservation_system_context,
)

LOGGER = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI parser for runtime checks and unified orchestration."""

    parser = argparse.ArgumentParser(
        description="Local RAG reservation chatbot CLI.",
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "bootstrap",
        help="Validate the local Ollama runtime and model availability.",
    )

    ask_parser = subparsers.add_parser(
        "ask",
        help="Run the FAQ/RAG path for a general user question.",
    )
    ask_parser.add_argument("--thread-id", help="Optional workflow thread identifier.")
    ask_parser.add_argument(
        "--message",
        required=True,
        help="User-facing question or request.",
    )

    submit_parser = subparsers.add_parser(
        "submit",
        help="Submit a reservation request into the unified workflow.",
    )
    submit_parser.add_argument("--thread-id", help="Optional workflow thread identifier.")
    submit_parser.add_argument("--name", required=True, help="Customer full name.")
    submit_parser.add_argument(
        "--car-number",
        required=True,
        help="Vehicle identifier used for the final reservation write.",
    )
    submit_parser.add_argument("--service", required=True, help="Reservation service name.")
    submit_parser.add_argument("--date", required=True, help="Reservation date.")
    submit_parser.add_argument("--time", required=True, help="Reservation time.")
    submit_parser.add_argument(
        "--party-size",
        required=True,
        type=int,
        help="Number of guests included in the reservation.",
    )
    submit_parser.add_argument(
        "--message",
        required=True,
        help="Original user-facing reservation request message.",
    )

    approve_parser = subparsers.add_parser(
        "approve",
        help="Approve a paused reservation workflow.",
    )
    approve_parser.add_argument("--thread-id", required=True, help="Workflow thread identifier.")
    approve_parser.add_argument(
        "--comment",
        default="",
        help="Optional administrator comment attached to the approval.",
    )

    reject_parser = subparsers.add_parser(
        "reject",
        help="Reject a paused reservation workflow.",
    )
    reject_parser.add_argument("--thread-id", required=True, help="Workflow thread identifier.")
    reject_parser.add_argument(
        "--comment",
        default="",
        help="Optional administrator comment attached to the rejection.",
    )

    status_parser = subparsers.add_parser(
        "status",
        help="Show the persisted status of a reservation workflow.",
    )
    status_parser.add_argument("--thread-id", required=True, help="Workflow thread identifier.")

    return parser


def build_admin_notifier(settings: AppSettings) -> AdminNotificationService:
    """Build the configured administrator notification transport."""

    mode = settings.admin_notification_mode.strip().lower()
    if mode not in {"log", "email"}:
        raise ValueError(
            "ADMIN_NOTIFICATION_MODE must be either 'log' or 'email'."
        )
    return AdminNotificationService(
        mode=mode,
        admin_email_to=settings.admin_email_to,
        admin_email_from=settings.admin_email_from,
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
    )


def build_mcp_client(settings: AppSettings) -> ReservationMcpClient:
    """Build the local MCP client used by the unified pipeline."""

    return ReservationMcpClient(
        server_factory=lambda: create_mcp_server(
            writer=ReservationWriter(settings.mcp_reservations_file_full_path)
        )
    )


def validate_local_runtime(settings: AppSettings) -> None:
    """Validate that Ollama is running and required models are available."""

    ollama_client = OllamaClient(settings=settings)

    try:
        ollama_client.ensure_connection()
        LOGGER.info("Ollama connection verified.")
        ollama_client.ensure_required_models()
        LOGGER.info("Required Ollama models are available locally.")
        LOGGER.info("Chat model: %s", settings.ollama_chat_model)
        LOGGER.info("Embedding model: %s", settings.ollama_embed_model)
        LOGGER.info("Knowledge base path: %s", settings.kb_source_path)
        LOGGER.info("SQLite path: %s", settings.sqlite_db_full_path)
        LOGGER.info("Chroma path: %s", settings.chroma_persist_path)
    except (OllamaConnectionError, OllamaModelError) as exc:
        LOGGER.error("%s", exc)
        raise SystemExit(1) from exc


def handle_ask_command(args: argparse.Namespace, settings: AppSettings) -> int:
    """Run the FAQ/RAG path for a general user message."""

    thread_id = args.thread_id or f"thread-{uuid4().hex[:12]}"
    with reservation_system_context(
        settings=settings,
        admin_notifier=build_admin_notifier(settings),
        mcp_client=build_mcp_client(settings),
    ) as orchestrator:
        result = orchestrator.process_user_request(
            ReservationSystemInput(
                thread_id=thread_id,
                user_message=args.message,
            )
        )

    print(result["final_user_message"])
    print(f"Thread ID: {thread_id}")
    print(f"Workflow status: {result.get('workflow_status', 'unknown')}")
    return 0


def handle_submit_command(args: argparse.Namespace, settings: AppSettings) -> int:
    """Submit a reservation request and pause for administrator review."""

    thread_id = args.thread_id or f"thread-{uuid4().hex[:12]}"
    with reservation_system_context(
        settings=settings,
        admin_notifier=build_admin_notifier(settings),
        mcp_client=build_mcp_client(settings),
    ) as orchestrator:
        result = orchestrator.process_user_request(
            ReservationSystemInput(
                thread_id=thread_id,
                user_message=args.message,
                customer_name=args.name,
                car_number=args.car_number,
                service_name=args.service,
                reservation_date=args.date,
                reservation_time=args.time,
                party_size=args.party_size,
            )
        )

    print(result["final_user_message"])
    print(f"Thread ID: {thread_id}")
    if result.get("guardrail_redactions"):
        redactions = ", ".join(result["guardrail_redactions"])
        print(f"Sanitized fields: {redactions}")
    if result.get("guardrail_block_reason"):
        print("Status: blocked_by_guardrails")
        return 1
    if result.get("validation_error"):
        print("Status: validation_failed")
        return 1
    if result.get("missing_fields"):
        print("Status: collecting_details")
        return 1
    if result.get("reservation_request_id"):
        print(f"Request ID: {result['reservation_request_id']}")
    print(f"Workflow status: {result.get('workflow_status', 'unknown')}")
    print(f"Approval status: {result.get('approval_status', 'not_started')}")
    return 0


def handle_admin_decision_command(
    *,
    thread_id: str,
    decision: Literal["approve", "reject"],
    comment: str,
    settings: AppSettings,
) -> int:
    """Resume a paused reservation workflow after an admin decision."""

    with reservation_system_context(
        settings=settings,
        admin_notifier=build_admin_notifier(settings),
        mcp_client=build_mcp_client(settings),
    ) as orchestrator:
        result = orchestrator.resume_after_admin_decision(
            thread_id=thread_id,
            decision=decision,
            admin_comment=comment,
        )
        state = orchestrator.get_state(thread_id)

    print(result["final_user_message"])
    print(f"Thread ID: {thread_id}")
    if state.get("reservation_request_id"):
        print(f"Request ID: {state['reservation_request_id']}")
    print(f"Workflow status: {state.get('workflow_status', 'unknown')}")
    print(f"Approval status: {state.get('approval_status', 'unknown')}")
    if state.get("admin_comment"):
        print(f"Admin comment: {state['admin_comment']}")
    if state.get("mcp_write_status"):
        print(f"MCP write status: {state['mcp_write_status']}")
    if state.get("mcp_file_path"):
        print(f"MCP file path: {state['mcp_file_path']}")
    return 0


def handle_status_command(thread_id: str, settings: AppSettings) -> int:
    """Print the persisted unified graph state for a workflow thread."""

    with reservation_system_context(
        settings=settings,
        admin_notifier=build_admin_notifier(settings),
        mcp_client=build_mcp_client(settings),
    ) as orchestrator:
        state = orchestrator.get_state(thread_id)

    if not state:
        raise ReservationNotFoundError(
            f"Reservation workflow state was not found for thread: {thread_id}"
        )

    print(f"Thread ID: {state.get('thread_id', thread_id)}")
    if state.get("reservation_request_id"):
        print(f"Request ID: {state['reservation_request_id']}")
    print(f"Intent: {state.get('intent', 'unknown')}")
    print(f"Workflow status: {state.get('workflow_status', 'unknown')}")
    print(f"Approval status: {state.get('approval_status', 'unknown')}")
    if state.get("customer_name"):
        print(f"Customer: {state['customer_name']}")
    if state.get("car_number"):
        print(f"Car number: {state['car_number']}")
    if state.get("service_name"):
        print(f"Service: {state['service_name']}")
    if state.get("reservation_date"):
        print(f"Date: {state['reservation_date']}")
    if state.get("reservation_time"):
        print(f"Time: {state['reservation_time']}")
    if state.get("reservation_period"):
        print(f"Reservation period: {state['reservation_period']}")
    if state.get("party_size") is not None:
        print(f"Party size: {state['party_size']}")
    if state.get("mcp_write_status"):
        print(f"MCP write status: {state['mcp_write_status']}")
    if state.get("mcp_file_path"):
        print(f"MCP file path: {state['mcp_file_path']}")
    if state.get("admin_comment"):
        print(f"Admin comment: {state['admin_comment']}")
    if state.get("last_error"):
        print(f"Last error: {state['last_error']}")
    return 0


def run_cli(args: argparse.Namespace, settings: AppSettings) -> int:
    """Dispatch the parsed CLI command."""

    command = args.command or "bootstrap"
    if command == "bootstrap":
        validate_local_runtime(settings)
        return 0
    if command == "ask":
        return handle_ask_command(args, settings)
    if command == "submit":
        return handle_submit_command(args, settings)
    if command == "approve":
        return handle_admin_decision_command(
            thread_id=args.thread_id,
            decision="approve",
            comment=args.comment,
            settings=settings,
        )
    if command == "reject":
        return handle_admin_decision_command(
            thread_id=args.thread_id,
            decision="reject",
            comment=args.comment,
            settings=settings,
        )
    if command == "status":
        return handle_status_command(args.thread_id, settings)
    raise ValueError(f"Unsupported command: {command}")


def main() -> None:
    """Run the CLI entrypoint for the local RAG reservation chatbot."""

    parser = build_parser()
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)

    try:
        raise SystemExit(run_cli(args, settings))
    except ReservationNotFoundError as exc:
        LOGGER.error("%s", exc)
        raise SystemExit(1) from exc
    except ValueError as exc:
        LOGGER.error("%s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
