"""RAG orchestration for hybrid retrieval and reservation workflows."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from modules.admin_notification import (
    AdminNotificationService,
    AdminReservationRequest,
)
from modules.db_handler import ReservationRepository
from modules.guardrails import sanitize_reservation_payload


AdminDecision = Literal["approve", "reject"]
BookingStatus = Literal["draft", "pending_approval", "approved", "rejected"]


class ReservationState(TypedDict, total=False):
    """State propagated through the reservation approval workflow."""

    thread_id: str
    user_message: str
    customer_name: str | None
    service_name: str | None
    reservation_date: str | None
    reservation_time: str | None
    party_size: int | None
    booking_status: BookingStatus
    missing_fields: list[str]
    reservation_request_id: str
    admin_notification_id: str
    admin_decision: AdminDecision
    admin_comment: str
    guardrail_redactions: list[str]
    guardrail_block_reason: str
    final_user_message: str


@dataclass(slots=True, frozen=True)
class ReservationRequestInput:
    """User-facing reservation data passed into the approval workflow."""

    thread_id: str
    user_message: str
    customer_name: str | None = None
    service_name: str | None = None
    reservation_date: str | None = None
    reservation_time: str | None = None
    party_size: int | None = None

    def to_state(self) -> ReservationState:
        """Convert the DTO into the graph state payload."""

        return {
            "thread_id": self.thread_id,
            "user_message": self.user_message,
            "customer_name": self.customer_name,
            "service_name": self.service_name,
            "reservation_date": self.reservation_date,
            "reservation_time": self.reservation_time,
            "party_size": self.party_size,
            "booking_status": "draft",
        }


def build_reservation_workflow(
    repository: ReservationRepository,
    admin_notifier: AdminNotificationService,
    *,
    checkpointer: Any | None = None,
):
    """Build a LangGraph reservation workflow with human approval."""

    repository.initialize_schema()
    active_checkpointer = checkpointer or InMemorySaver()

    def collect_reservation_details(state: ReservationState) -> ReservationState:
        missing_fields = _determine_missing_fields(state)
        if missing_fields:
            missing_summary = ", ".join(missing_fields)
            return {
                "missing_fields": missing_fields,
                "booking_status": "draft",
                "final_user_message": (
                    "I need a few more reservation details before I can submit "
                    f"this request: {missing_summary}."
                ),
            }

        return {
            "missing_fields": [],
            "booking_status": "draft",
        }

    def create_pending_request(state: ReservationState) -> ReservationState:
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
            "booking_status": record.status,
        }

    def apply_guardrails(state: ReservationState) -> ReservationState:
        guardrail_result = sanitize_reservation_payload(
            customer_name=str(state["customer_name"]),
            service_name=str(state["service_name"]),
            user_message=str(state["user_message"]),
        )
        if guardrail_result.blocked:
            return {
                "customer_name": guardrail_result.customer_name,
                "service_name": guardrail_result.service_name,
                "user_message": guardrail_result.user_message,
                "guardrail_redactions": list(guardrail_result.redacted_categories),
                "guardrail_block_reason": guardrail_result.block_reason or "",
                "booking_status": "draft",
                "final_user_message": (
                    "I could not submit this reservation because the request "
                    "contains sensitive financial or authentication data. "
                    "Please remove those details and try again."
                ),
            }

        return {
            "customer_name": guardrail_result.customer_name,
            "service_name": guardrail_result.service_name,
            "user_message": guardrail_result.user_message,
            "guardrail_redactions": list(guardrail_result.redacted_categories),
            "guardrail_block_reason": "",
        }

    def notify_admin(state: ReservationState) -> ReservationState:
        notification_result = admin_notifier.notify_admin(
            AdminReservationRequest(
                reservation_request_id=state["reservation_request_id"],
                customer_name=str(state["customer_name"]),
                service_name=str(state["service_name"]),
                reservation_date=str(state["reservation_date"]),
                reservation_time=str(state["reservation_time"]),
                party_size=int(state["party_size"]),
                user_message=str(state["user_message"]),
            )
        )
        repository.set_admin_notification(
            state["reservation_request_id"],
            notification_result.notification_id,
        )
        redaction_notice = ""
        if state.get("guardrail_redactions"):
            redactions = ", ".join(state["guardrail_redactions"])
            redaction_notice = (
                f" Sensitive content was sanitized before review: {redactions}."
            )
        return {
            "admin_notification_id": notification_result.notification_id,
            "final_user_message": (
                "Your reservation request is pending administrator approval. "
                f"Reference: {state['reservation_request_id']}."
                f"{redaction_notice}"
            ),
        }

    def wait_for_admin_decision(state: ReservationState) -> ReservationState:
        decision_payload = interrupt(
            {
                "reservation_request_id": state["reservation_request_id"],
                "customer_name": state["customer_name"],
                "service_name": state["service_name"],
                "reservation_date": state["reservation_date"],
                "reservation_time": state["reservation_time"],
                "party_size": state["party_size"],
                "booking_status": state["booking_status"],
            }
        )
        decision = _normalize_admin_decision(decision_payload)
        return {
            "admin_decision": decision,
            "admin_comment": str(decision_payload.get("comment", "")),
        }

    def finalize_approved_reservation(state: ReservationState) -> ReservationState:
        record = repository.apply_admin_decision(
            state["reservation_request_id"],
            decision="approve",
            admin_comment=str(state.get("admin_comment", "")),
        )
        return {
            "booking_status": record.status,
            "final_user_message": (
                "Your reservation has been approved and confirmed. "
                f"Reference: {record.request_id}."
            ),
        }

    def finalize_rejected_reservation(state: ReservationState) -> ReservationState:
        record = repository.apply_admin_decision(
            state["reservation_request_id"],
            decision="reject",
            admin_comment=str(state.get("admin_comment", "")),
        )
        return {
            "booking_status": record.status,
            "final_user_message": (
                "Your reservation request was reviewed and rejected by the "
                f"administrator. Reference: {record.request_id}."
            ),
        }

    graph = StateGraph(ReservationState)
    graph.add_node("collect_reservation_details", collect_reservation_details)
    graph.add_node("apply_guardrails", apply_guardrails)
    graph.add_node("create_pending_request", create_pending_request)
    graph.add_node("notify_admin", notify_admin)
    graph.add_node("wait_for_admin_decision", wait_for_admin_decision)
    graph.add_node("finalize_approved_reservation", finalize_approved_reservation)
    graph.add_node("finalize_rejected_reservation", finalize_rejected_reservation)

    graph.add_edge(START, "collect_reservation_details")
    graph.add_conditional_edges(
        "collect_reservation_details",
        _route_after_collection,
        {
            "missing_details": END,
            "apply_guardrails": "apply_guardrails",
        },
    )
    graph.add_conditional_edges(
        "apply_guardrails",
        _route_after_guardrails,
        {
            "blocked_by_guardrails": END,
            "create_pending_request": "create_pending_request",
        },
    )
    graph.add_edge("create_pending_request", "notify_admin")
    graph.add_edge("notify_admin", "wait_for_admin_decision")
    graph.add_conditional_edges(
        "wait_for_admin_decision",
        _route_after_admin_decision,
        {
            "finalize_approved_reservation": "finalize_approved_reservation",
            "finalize_rejected_reservation": "finalize_rejected_reservation",
        },
    )
    graph.add_edge("finalize_approved_reservation", END)
    graph.add_edge("finalize_rejected_reservation", END)

    return graph.compile(checkpointer=active_checkpointer)


@dataclass(slots=True)
class ReservationWorkflowService:
    """Facade around the LangGraph reservation approval workflow."""

    repository: ReservationRepository
    admin_notifier: AdminNotificationService
    checkpointer: Any | None = None
    graph: Any = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Compile the workflow graph once during service construction."""

        self.graph = build_reservation_workflow(
            self.repository,
            self.admin_notifier,
            checkpointer=self.checkpointer,
        )

    def submit_reservation(
        self,
        request_input: ReservationRequestInput,
    ) -> ReservationState:
        """Start a reservation workflow that may pause for human approval."""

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
    ) -> ReservationState:
        """Resume a paused reservation workflow after an admin decision."""

        return self.graph.invoke(
            Command(resume={"decision": decision, "comment": admin_comment}),
            config=self._config_for_thread(thread_id),
        )

    @staticmethod
    def build_repository(database_path: str | Path) -> ReservationRepository:
        """Construct a repository using the supplied SQLite database path."""

        return ReservationRepository(database_path=Path(database_path))

    def get_reservation_status(self, thread_id: str):
        """Return the persisted reservation record for a workflow thread."""

        return self.repository.get_request_by_thread(thread_id)

    @staticmethod
    def _config_for_thread(thread_id: str) -> dict[str, dict[str, str]]:
        """Build the LangGraph config for a persisted thread."""

        return {"configurable": {"thread_id": thread_id}}


def _determine_missing_fields(state: ReservationState) -> list[str]:
    """Return the required reservation fields that are still missing."""

    required_fields = {
        "customer_name": state.get("customer_name"),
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
    return missing_fields


def _route_after_collection(state: ReservationState) -> str:
    """Choose the next node after validating user-supplied reservation data."""

    return "missing_details" if state.get("missing_fields") else "apply_guardrails"


def _route_after_guardrails(state: ReservationState) -> str:
    """Choose the next node after sanitizing the reservation payload."""

    if state.get("guardrail_block_reason"):
        return "blocked_by_guardrails"
    return "create_pending_request"


def _route_after_admin_decision(state: ReservationState) -> str:
    """Choose the next node based on the administrator's decision."""

    if state["admin_decision"] == "approve":
        return "finalize_approved_reservation"
    return "finalize_rejected_reservation"


def _normalize_admin_decision(payload: dict[str, Any]) -> AdminDecision:
    """Validate and normalize an admin resume payload."""

    decision = str(payload.get("decision", "")).strip().lower()
    if decision not in {"approve", "reject"}:
        raise ValueError("Admin decision must be either 'approve' or 'reject'.")
    return decision


@contextmanager
def reservation_workflow_context(
    *,
    reservation_db_path: str | Path,
    checkpoint_db_path: str | Path,
    admin_notifier: AdminNotificationService,
) -> Iterator[ReservationWorkflowService]:
    """Yield a reservation workflow service backed by SQLite checkpoints."""

    reservation_db = Path(reservation_db_path)
    checkpoint_db = Path(checkpoint_db_path)
    reservation_db.parent.mkdir(parents=True, exist_ok=True)
    checkpoint_db.parent.mkdir(parents=True, exist_ok=True)

    repository = ReservationRepository(database_path=reservation_db)
    with SqliteSaver.from_conn_string(str(checkpoint_db)) as checkpointer:
        yield ReservationWorkflowService(
            repository=repository,
            admin_notifier=admin_notifier,
            checkpointer=checkpointer,
        )
