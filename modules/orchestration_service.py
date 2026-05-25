"""Unified LangGraph orchestration for the reservation system."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from config.settings import AppSettings
from modules.admin_notification import AdminNotificationService, AdminReservationRequest
from modules.db_handler import ReservationRepository
from modules.guardrails import normalize_text, sanitize_free_text
from modules.mcp_client import McpInvocationError, ReservationMcpClient
from mcp_server.validation import validate_car_number


IntentType = Literal["faq", "reservation", "unknown"]
WorkflowStatus = Literal[
    "received",
    "rag_answered",
    "collecting_details",
    "pending_approval",
    "approved",
    "rejected",
    "writing_to_mcp",
    "written_to_file",
    "write_failed",
    "completed",
    "error",
]
ApprovalStatus = Literal["not_started", "pending", "approved", "rejected"]
McpWriteStatus = Literal["not_started", "succeeded", "failed"]
AdminDecision = Literal["approve", "reject"]


class ReservationSystemState(TypedDict, total=False):
    """State propagated through the unified reservation orchestration graph."""

    thread_id: str
    user_message: str
    customer_name: str | None
    car_number: str | None
    service_name: str | None
    reservation_date: str | None
    reservation_time: str | None
    reservation_period: str | None
    party_size: int | None
    intent: IntentType
    workflow_status: WorkflowStatus
    static_context_chunks: list[str]
    dynamic_context: dict[str, str | int | float | bool | None]
    rag_answer: str
    retrieval_error: str | None
    missing_fields: list[str]
    validation_error: str | None
    reservation_request_id: str | None
    admin_notification_id: str | None
    approval_status: ApprovalStatus
    admin_decision: AdminDecision | None
    admin_comment: str | None
    approval_time: str | None
    mcp_payload: dict[str, str]
    mcp_write_status: McpWriteStatus
    mcp_appended_line: str | None
    mcp_file_path: str | None
    mcp_error: str | None
    guardrail_redactions: list[str]
    guardrail_block_reason: str | None
    final_user_message: str
    errors: list[str]
    last_error: str | None


@dataclass(slots=True, frozen=True)
class ReservationSystemInput:
    """Input payload used to start the unified reservation graph."""

    thread_id: str
    user_message: str
    customer_name: str | None = None
    car_number: str | None = None
    service_name: str | None = None
    reservation_date: str | None = None
    reservation_time: str | None = None
    party_size: int | None = None

    def to_state(self) -> ReservationSystemState:
        """Convert the input DTO into the orchestration state payload."""

        return {
            "thread_id": self.thread_id,
            "user_message": self.user_message,
            "customer_name": self.customer_name,
            "car_number": self.car_number,
            "service_name": self.service_name,
            "reservation_date": self.reservation_date,
            "reservation_time": self.reservation_time,
            "party_size": self.party_size,
            "intent": "unknown",
            "workflow_status": "received",
            "static_context_chunks": [],
            "dynamic_context": {},
            "missing_fields": [],
            "approval_status": "not_started",
            "mcp_write_status": "not_started",
            "guardrail_redactions": [],
            "errors": [],
        }


def build_unified_reservation_graph(
    *,
    settings: AppSettings,
    repository: ReservationRepository,
    admin_notifier: AdminNotificationService,
    mcp_client: ReservationMcpClient,
    checkpointer: Any | None = None,
):
    """Build the unified LangGraph pipeline for the reservation system."""

    repository.initialize_schema()
    active_checkpointer = checkpointer or InMemorySaver()

    def guardrails_node(state: ReservationSystemState) -> ReservationSystemState:
        try:
            redactions: list[str] = []
            blocked_reason: str | None = None

            message_result = sanitize_free_text(str(state["user_message"]))
            if message_result.redacted_categories:
                redactions.extend(message_result.redacted_categories)
            if message_result.blocked:
                blocked_reason = message_result.block_reason

            service_name = state.get("service_name")
            if service_name:
                service_result = sanitize_free_text(str(service_name))
                if service_result.redacted_categories:
                    redactions.extend(service_result.redacted_categories)
                if service_result.blocked and blocked_reason is None:
                    blocked_reason = service_result.block_reason
                service_name = service_result.sanitized_text

            customer_name = state.get("customer_name")
            car_number = state.get("car_number")
            updates: ReservationSystemState = {
                "user_message": message_result.sanitized_text,
                "customer_name": (
                    normalize_text(str(customer_name)) if customer_name else customer_name
                ),
                "car_number": normalize_text(str(car_number)).upper() if car_number else car_number,
                "service_name": service_name,
                "guardrail_redactions": sorted(set(redactions)),
                "guardrail_block_reason": blocked_reason,
            }
            if blocked_reason:
                updates["workflow_status"] = "error"
                updates["final_user_message"] = (
                    "I could not continue because the request contains sensitive "
                    "financial or authentication data. Please remove it and try again."
                )
                updates["last_error"] = blocked_reason
                updates["errors"] = list(state.get("errors", [])) + [blocked_reason]
            return updates
        except Exception as exc:  # pragma: no cover - defensive branch
            error_message = f"Guardrail processing failed: {exc}"
            return _error_update(state, error_message)

    def intent_router_node(state: ReservationSystemState) -> ReservationSystemState:
        reservation_signals = [
            state.get("customer_name"),
            state.get("car_number"),
            state.get("service_name"),
            state.get("reservation_date"),
            state.get("reservation_time"),
            state.get("party_size"),
        ]
        message = str(state.get("user_message", "")).lower()
        reservation_keywords = ("reserve", "reservation", "book", "booking", "parking")
        intent: IntentType = (
            "reservation"
            if any(signal not in (None, "", 0) for signal in reservation_signals)
            or any(keyword in message for keyword in reservation_keywords)
            else "faq"
        )
        return {
            "intent": intent,
            "workflow_status": "collecting_details" if intent == "reservation" else "received",
        }

    def retrieve_static_context_node(state: ReservationSystemState) -> ReservationSystemState:
        try:
            chunks = _retrieve_static_context(
                query=str(state.get("user_message", "")),
                kb_source_path=settings.kb_source_path,
                limit=settings.top_k_results,
            )
            return {"static_context_chunks": chunks, "retrieval_error": None}
        except Exception as exc:  # pragma: no cover - defensive branch
            return {
                "static_context_chunks": [],
                "retrieval_error": f"Static knowledge retrieval failed: {exc}",
            }

    def query_dynamic_data_node(state: ReservationSystemState) -> ReservationSystemState:
        dynamic_context, error_message = _query_dynamic_context(
            settings.sqlite_db_full_path,
            reservation_date=state.get("reservation_date"),
            reservation_time=state.get("reservation_time"),
        )
        return {
            "dynamic_context": dynamic_context,
            "retrieval_error": error_message or state.get("retrieval_error"),
        }

    def generate_rag_response_node(state: ReservationSystemState) -> ReservationSystemState:
        chunks = state.get("static_context_chunks", [])
        dynamic_context = state.get("dynamic_context", {})
        response_parts: list[str] = []

        if chunks:
            response_parts.append("Relevant local knowledge:")
            response_parts.extend(chunks[:2])

        if dynamic_context:
            response_parts.append(
                "Live data snapshot: "
                + ", ".join(f"{key}={value}" for key, value in dynamic_context.items())
            )

        if not response_parts:
            response_parts.append(
                "I could not find relevant local context, but the system is available."
            )

        if state.get("retrieval_error"):
            response_parts.append(f"Retrieval note: {state['retrieval_error']}")

        rag_answer = " ".join(response_parts)
        return {
            "rag_answer": rag_answer,
            "final_user_message": rag_answer,
            "workflow_status": "rag_answered",
        }

    def collect_reservation_details_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        reservation_period = state.get("reservation_period")
        if reservation_period is None and state.get("reservation_date") and state.get("reservation_time"):
            reservation_period = _build_reservation_period(
                str(state["reservation_date"]),
                str(state["reservation_time"]),
            )

        required_fields = {
            "customer_name": state.get("customer_name"),
            "car_number": state.get("car_number"),
            "service_name": state.get("service_name"),
            "reservation_date": state.get("reservation_date"),
            "reservation_time": state.get("reservation_time"),
            "party_size": state.get("party_size"),
        }
        missing_fields = [
            field_name
            for field_name, value in required_fields.items()
            if value is None
            or value == 0
            or (isinstance(value, str) and value.strip() == "")
        ]
        return {
            "reservation_period": reservation_period,
            "missing_fields": missing_fields,
            "workflow_status": "collecting_details",
        }

    def ask_for_missing_details_node(state: ReservationSystemState) -> ReservationSystemState:
        missing_summary = ", ".join(state.get("missing_fields", []))
        return {
            "final_user_message": (
                "I need a few more reservation details before I can continue: "
                f"{missing_summary}."
            ),
            "workflow_status": "collecting_details",
        }

    def validate_reservation_payload_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        try:
            if state.get("party_size") is not None and int(state["party_size"]) <= 0:
                raise ValueError("Party size must be greater than zero.")
            if state.get("car_number"):
                normalized_car_number = validate_car_number(str(state["car_number"]))
            else:
                normalized_car_number = state.get("car_number")

            return {
                "car_number": normalized_car_number,
                "validation_error": None,
            }
        except Exception as exc:
            error_message = str(exc)
            return {
                "validation_error": error_message,
                "workflow_status": "error",
                "final_user_message": (
                    "I could not validate the reservation details: "
                    f"{error_message}"
                ),
                "last_error": error_message,
                "errors": list(state.get("errors", [])) + [error_message],
            }

    def check_availability_and_pricing_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        dynamic_context, error_message = _query_dynamic_context(
            settings.sqlite_db_full_path,
            reservation_date=state.get("reservation_date"),
            reservation_time=state.get("reservation_time"),
        )
        updates: ReservationSystemState = {
            "dynamic_context": dynamic_context,
            "workflow_status": "collecting_details",
        }
        if error_message:
            updates["retrieval_error"] = error_message
        return updates

    def create_pending_request_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        try:
            record = repository.create_pending_reservation(
                thread_id=str(state["thread_id"]),
                customer_name=str(state["customer_name"]),
                service_name=str(state["service_name"]),
                reservation_date=str(state["reservation_date"]),
                reservation_time=str(state["reservation_time"]),
                party_size=int(state["party_size"]),
                user_message=str(state["user_message"]),
            )
            return {
                "reservation_request_id": record.request_id,
                "workflow_status": "pending_approval",
                "approval_status": "pending",
            }
        except Exception as exc:
            return _error_update(state, f"Failed to persist reservation request: {exc}")

    def notify_admin_node(state: ReservationSystemState) -> ReservationSystemState:
        try:
            notification_result = admin_notifier.notify_admin(
                AdminReservationRequest(
                    reservation_request_id=str(state["reservation_request_id"]),
                    customer_name=str(state["customer_name"]),
                    service_name=str(state["service_name"]),
                    reservation_date=str(state["reservation_date"]),
                    reservation_time=str(state["reservation_time"]),
                    party_size=int(state["party_size"]),
                    user_message=str(state["user_message"]),
                )
            )
            repository.set_admin_notification(
                str(state["reservation_request_id"]),
                notification_result.notification_id,
            )
            return {
                "admin_notification_id": notification_result.notification_id,
                "final_user_message": (
                    "Your reservation request is pending administrator approval. "
                    f"Reference: {state['reservation_request_id']}."
                ),
            }
        except Exception as exc:
            return _error_update(state, f"Failed to notify the administrator: {exc}")

    def wait_for_admin_decision_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        decision_payload = interrupt(
            {
                "reservation_request_id": state["reservation_request_id"],
                "customer_name": state["customer_name"],
                "car_number": state.get("car_number"),
                "service_name": state["service_name"],
                "reservation_date": state["reservation_date"],
                "reservation_time": state["reservation_time"],
                "reservation_period": state.get("reservation_period"),
                "party_size": state["party_size"],
                "approval_status": state["approval_status"],
            }
        )
        decision = _normalize_admin_decision(decision_payload)
        approval_time = str(
            decision_payload.get("approval_time") or datetime.now(UTC).isoformat()
        )
        return {
            "admin_decision": decision,
            "admin_comment": str(decision_payload.get("comment", "")),
            "approval_time": approval_time,
        }

    def mark_reservation_rejected_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        try:
            repository.apply_admin_decision(
                str(state["reservation_request_id"]),
                decision="reject",
                admin_comment=str(state.get("admin_comment", "")),
            )
            return {
                "approval_status": "rejected",
                "workflow_status": "rejected",
                "final_user_message": (
                    "Your reservation request was reviewed and rejected by the "
                    f"administrator. Reference: {state['reservation_request_id']}."
                ),
            }
        except Exception as exc:
            return _error_update(state, f"Failed to store rejection status: {exc}")

    def mark_reservation_approved_node(
        state: ReservationSystemState,
    ) -> ReservationSystemState:
        try:
            repository.apply_admin_decision(
                str(state["reservation_request_id"]),
                decision="approve",
                admin_comment=str(state.get("admin_comment", "")),
            )
            return {
                "approval_status": "approved",
                "workflow_status": "approved",
            }
        except Exception as exc:
            return _error_update(state, f"Failed to store approval status: {exc}")

    def build_mcp_payload_node(state: ReservationSystemState) -> ReservationSystemState:
        payload = {
            "name": str(state["customer_name"]),
            "car_number": str(state["car_number"]),
            "reservation_period": str(state["reservation_period"]),
            "approval_time": str(state["approval_time"]),
        }
        return {
            "mcp_payload": payload,
            "workflow_status": "writing_to_mcp",
        }

    def invoke_mcp_write_node(state: ReservationSystemState) -> ReservationSystemState:
        try:
            result = mcp_client.write_reservation(**state["mcp_payload"])
            return {
                "mcp_write_status": "succeeded",
                "mcp_appended_line": result.appended_line,
                "mcp_file_path": result.file_path,
                "mcp_error": None,
            }
        except McpInvocationError as exc:
            error_message = str(exc)
            return {
                "mcp_write_status": "failed",
                "mcp_error": error_message,
                "workflow_status": "write_failed",
                "final_user_message": (
                    "Your reservation was approved, but the final MCP write step "
                    "failed. Please retry or complete the write manually."
                ),
                "last_error": error_message,
                "errors": list(state.get("errors", [])) + [error_message],
            }

    def finalize_written_node(state: ReservationSystemState) -> ReservationSystemState:
        return {
            "workflow_status": "written_to_file",
            "final_user_message": (
                "Your reservation was approved and written to the confirmed "
                f"reservation file. Reference: {state['reservation_request_id']}."
            ),
        }

    def finalize_write_failed_node(state: ReservationSystemState) -> ReservationSystemState:
        return {
            "workflow_status": "write_failed",
            "final_user_message": state.get(
                "final_user_message",
                "The reservation could not be written to the final MCP target.",
            ),
        }

    graph = StateGraph(ReservationSystemState)
    graph.add_node("guardrails_node", guardrails_node)
    graph.add_node("intent_router_node", intent_router_node)
    graph.add_node("retrieve_static_context_node", retrieve_static_context_node)
    graph.add_node("query_dynamic_data_node", query_dynamic_data_node)
    graph.add_node("generate_rag_response_node", generate_rag_response_node)
    graph.add_node("collect_reservation_details_node", collect_reservation_details_node)
    graph.add_node("ask_for_missing_details_node", ask_for_missing_details_node)
    graph.add_node("validate_reservation_payload_node", validate_reservation_payload_node)
    graph.add_node("check_availability_and_pricing_node", check_availability_and_pricing_node)
    graph.add_node("create_pending_request_node", create_pending_request_node)
    graph.add_node("notify_admin_node", notify_admin_node)
    graph.add_node("wait_for_admin_decision_node", wait_for_admin_decision_node)
    graph.add_node("mark_reservation_rejected_node", mark_reservation_rejected_node)
    graph.add_node("mark_reservation_approved_node", mark_reservation_approved_node)
    graph.add_node("build_mcp_payload_node", build_mcp_payload_node)
    graph.add_node("invoke_mcp_write_node", invoke_mcp_write_node)
    graph.add_node("finalize_written_node", finalize_written_node)
    graph.add_node("finalize_write_failed_node", finalize_write_failed_node)

    graph.add_edge(START, "guardrails_node")
    graph.add_conditional_edges(
        "guardrails_node",
        _route_after_guardrails,
        {
            "blocked": END,
            "intent_router_node": "intent_router_node",
        },
    )
    graph.add_conditional_edges(
        "intent_router_node",
        _route_after_intent,
        {
            "retrieve_static_context_node": "retrieve_static_context_node",
            "collect_reservation_details_node": "collect_reservation_details_node",
        },
    )
    graph.add_edge("retrieve_static_context_node", "query_dynamic_data_node")
    graph.add_edge("query_dynamic_data_node", "generate_rag_response_node")
    graph.add_edge("generate_rag_response_node", END)
    graph.add_conditional_edges(
        "collect_reservation_details_node",
        _route_after_detail_collection,
        {
            "ask_for_missing_details_node": "ask_for_missing_details_node",
            "validate_reservation_payload_node": "validate_reservation_payload_node",
        },
    )
    graph.add_edge("ask_for_missing_details_node", END)
    graph.add_conditional_edges(
        "validate_reservation_payload_node",
        _route_after_validation,
        {
            "validation_failed": END,
            "check_availability_and_pricing_node": "check_availability_and_pricing_node",
        },
    )
    graph.add_edge("check_availability_and_pricing_node", "create_pending_request_node")
    graph.add_conditional_edges(
        "create_pending_request_node",
        _route_after_pending_creation,
        {
            "failed": END,
            "notify_admin_node": "notify_admin_node",
        },
    )
    graph.add_conditional_edges(
        "notify_admin_node",
        _route_after_admin_notification,
        {
            "failed": END,
            "wait_for_admin_decision_node": "wait_for_admin_decision_node",
        },
    )
    graph.add_conditional_edges(
        "wait_for_admin_decision_node",
        _route_after_admin_decision,
        {
            "mark_reservation_rejected_node": "mark_reservation_rejected_node",
            "mark_reservation_approved_node": "mark_reservation_approved_node",
        },
    )
    graph.add_edge("mark_reservation_rejected_node", END)
    graph.add_conditional_edges(
        "mark_reservation_approved_node",
        _route_after_approval_persist,
        {
            "failed": END,
            "build_mcp_payload_node": "build_mcp_payload_node",
        },
    )
    graph.add_edge("build_mcp_payload_node", "invoke_mcp_write_node")
    graph.add_conditional_edges(
        "invoke_mcp_write_node",
        _route_after_mcp_write,
        {
            "finalize_written_node": "finalize_written_node",
            "finalize_write_failed_node": "finalize_write_failed_node",
        },
    )
    graph.add_edge("finalize_written_node", END)
    graph.add_edge("finalize_write_failed_node", END)

    return graph.compile(checkpointer=active_checkpointer)


@dataclass(slots=True)
class ReservationSystemOrchestrator:
    """Facade around the unified reservation orchestration graph."""

    settings: AppSettings
    repository: ReservationRepository
    admin_notifier: AdminNotificationService
    mcp_client: ReservationMcpClient
    checkpointer: Any | None = None
    graph: Any = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Compile the unified graph once during service construction."""

        self.graph = build_unified_reservation_graph(
            settings=self.settings,
            repository=self.repository,
            admin_notifier=self.admin_notifier,
            mcp_client=self.mcp_client,
            checkpointer=self.checkpointer,
        )

    def process_user_request(
        self,
        request_input: ReservationSystemInput,
    ) -> ReservationSystemState:
        """Start the unified reservation workflow for a user request."""

        return self.graph.invoke(
            request_input.to_state(),
            config=self._config_for_thread(request_input.thread_id),
        )

    def resume_after_admin_decision(
        self,
        *,
        thread_id: str,
        decision: AdminDecision,
        admin_comment: str = "",
        approval_time: str | None = None,
    ) -> ReservationSystemState:
        """Resume a paused workflow after an admin decision is supplied."""

        payload: dict[str, str] = {
            "decision": decision,
            "comment": admin_comment,
        }
        if approval_time:
            payload["approval_time"] = approval_time
        return self.graph.invoke(
            Command(resume=payload),
            config=self._config_for_thread(thread_id),
        )

    def get_state(self, thread_id: str) -> ReservationSystemState:
        """Return the latest persisted graph state for a thread."""

        snapshot = self.graph.get_state(self._config_for_thread(thread_id))
        return dict(snapshot.values)

    @staticmethod
    def _config_for_thread(thread_id: str) -> dict[str, dict[str, str]]:
        """Build the LangGraph thread config for a workflow instance."""

        return {"configurable": {"thread_id": thread_id}}


@contextmanager
def reservation_system_context(
    *,
    settings: AppSettings,
    admin_notifier: AdminNotificationService,
    mcp_client: ReservationMcpClient,
) -> Iterator[ReservationSystemOrchestrator]:
    """Yield the unified reservation orchestrator with persisted checkpoints."""

    reservation_db = settings.sqlite_db_full_path
    checkpoint_db = settings.langgraph_checkpoint_db_full_path
    reservation_db.parent.mkdir(parents=True, exist_ok=True)
    checkpoint_db.parent.mkdir(parents=True, exist_ok=True)

    repository = ReservationRepository(database_path=reservation_db)
    with SqliteSaver.from_conn_string(str(checkpoint_db)) as checkpointer:
        yield ReservationSystemOrchestrator(
            settings=settings,
            repository=repository,
            admin_notifier=admin_notifier,
            mcp_client=mcp_client,
            checkpointer=checkpointer,
        )


def _route_after_guardrails(state: ReservationSystemState) -> str:
    """Route away from the graph when guardrails block the request."""

    return "blocked" if state.get("guardrail_block_reason") else "intent_router_node"


def _route_after_intent(state: ReservationSystemState) -> str:
    """Route between the FAQ/RAG path and the reservation path."""

    if state.get("intent") == "reservation":
        return "collect_reservation_details_node"
    return "retrieve_static_context_node"


def _route_after_detail_collection(state: ReservationSystemState) -> str:
    """Route after checking which reservation fields are still missing."""

    if state.get("missing_fields"):
        return "ask_for_missing_details_node"
    return "validate_reservation_payload_node"


def _route_after_validation(state: ReservationSystemState) -> str:
    """Route after payload validation."""

    return "validation_failed" if state.get("validation_error") else "check_availability_and_pricing_node"


def _route_after_pending_creation(state: ReservationSystemState) -> str:
    """Route after persisting the pending reservation request."""

    if state.get("last_error") and state.get("workflow_status") == "error":
        return "failed"
    return "notify_admin_node"


def _route_after_admin_notification(state: ReservationSystemState) -> str:
    """Route after notifying the administrator."""

    if state.get("last_error") and state.get("workflow_status") == "error":
        return "failed"
    return "wait_for_admin_decision_node"


def _route_after_approval_persist(state: ReservationSystemState) -> str:
    """Route after storing the approval result."""

    if state.get("last_error") and state.get("workflow_status") == "error":
        return "failed"
    return "build_mcp_payload_node"


def _route_after_admin_decision(state: ReservationSystemState) -> str:
    """Choose the next branch after the human approval step."""

    if state.get("admin_decision") == "approve":
        return "mark_reservation_approved_node"
    return "mark_reservation_rejected_node"


def _route_after_mcp_write(state: ReservationSystemState) -> str:
    """Route depending on whether the MCP write succeeded."""

    if state.get("mcp_write_status") == "succeeded":
        return "finalize_written_node"
    return "finalize_write_failed_node"


def _error_update(
    state: ReservationSystemState,
    error_message: str,
) -> ReservationSystemState:
    """Create a consistent graph update for recoverable node failures."""

    return {
        "workflow_status": "error",
        "last_error": error_message,
        "errors": list(state.get("errors", [])) + [error_message],
        "final_user_message": (
            "I could not complete the reservation workflow because an internal "
            f"step failed: {error_message}"
        ),
    }


def _normalize_admin_decision(payload: dict[str, Any]) -> AdminDecision:
    """Validate and normalize an admin decision payload."""

    decision = str(payload.get("decision", "")).strip().lower()
    if decision not in {"approve", "reject"}:
        raise ValueError("Admin decision must be either 'approve' or 'reject'.")
    return decision  # type: ignore[return-value]


def _build_reservation_period(reservation_date: str, reservation_time: str) -> str:
    """Build a default reservation period from a start date and time."""

    start_dt = datetime.strptime(
        f"{reservation_date} {reservation_time}",
        "%Y-%m-%d %H:%M",
    )
    end_dt = start_dt + timedelta(hours=2)
    return (
        f"{start_dt.strftime('%Y-%m-%d %H:%M')} - "
        f"{end_dt.strftime('%Y-%m-%d %H:%M')}"
    )


def _retrieve_static_context(
    *,
    query: str,
    kb_source_path: Path,
    limit: int,
) -> list[str]:
    """Retrieve simple local context chunks using keyword-overlap scoring."""

    query_tokens = _tokenize(query)
    if not kb_source_path.exists():
        return []

    scored_chunks: list[tuple[int, str]] = []
    for file_path in sorted(kb_source_path.glob("*.md")):
        content = file_path.read_text(encoding="utf-8")
        score = len(query_tokens & _tokenize(content))
        if score > 0:
            snippet = " ".join(content.split())[:240]
            scored_chunks.append((score, f"{file_path.stem}: {snippet}"))

    scored_chunks.sort(key=lambda item: item[0], reverse=True)
    return [chunk for _, chunk in scored_chunks[:limit]]


def _query_dynamic_context(
    sqlite_db_path: Path,
    *,
    reservation_date: str | None,
    reservation_time: str | None,
) -> tuple[dict[str, str | int | float | bool | None], str | None]:
    """Query lightweight dynamic context from the local SQLite database."""

    if not sqlite_db_path.exists():
        return {}, None

    try:
        with sqlite3.connect(sqlite_db_path) as conn:
            conn.row_factory = sqlite3.Row
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

            context: dict[str, str | int | float | bool | None] = {}
            if "availability" in tables and reservation_date and reservation_time:
                availability_row = conn.execute(
                    """
                    SELECT COUNT(*) AS available_count
                    FROM availability
                    WHERE reservation_date = ?
                      AND reservation_time = ?
                      AND is_available = 1
                    """,
                    (reservation_date, reservation_time),
                ).fetchone()
                context["available_slots"] = (
                    availability_row["available_count"] if availability_row else 0
                )

            if "pricing" in tables:
                pricing_row = conn.execute(
                    """
                    SELECT MIN(price_amount) AS minimum_price
                    FROM pricing
                    """
                ).fetchone()
                if pricing_row and pricing_row["minimum_price"] is not None:
                    context["minimum_price"] = pricing_row["minimum_price"]

            return context, None
    except sqlite3.Error as exc:
        return {}, f"Dynamic data query failed: {exc}"


def _tokenize(text: str) -> set[str]:
    """Tokenize text into lowercase alphanumeric search terms."""

    return {token for token in re.findall(r"[a-z0-9]{3,}", text.lower())}
