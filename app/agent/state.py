from __future__ import annotations

import operator
import uuid
from collections.abc import Awaitable
from typing import Annotated, Any, Literal, NotRequired, Protocol, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

MessageStatus = Literal[
    "queued",
    "planning",
    "running",
    "completed",
    "failed",
    "cancelled",
]


class PlanStep(TypedDict):
    index: int
    title: str | None
    description: str
    status: Literal["pending", "running", "completed", "failed", "skipped"]
    result_summary: str | None


class StepResult(TypedDict):
    step_index: int
    title: str | None
    description: str
    status: Literal["completed", "failed", "skipped"]
    result_summary: str | None
    data: NotRequired[dict[str, Any]]


class AttachmentContext(TypedDict):
    id: str
    file_name: str
    mime_type: str | None
    storage_url: str
    storage_key: str
    source: Literal["upload", "sandbox"]
    content: str | None
    summary: str | None
    local_path: str | None
    metadata: NotRequired[dict[str, Any]]


class EventPublisher(Protocol):
    async def publish(
        self,
        event: dict[str, Any],
        *,
        status: MessageStatus,
        step_index: int | None = None,
        source: str = "system",
        display_text: str | None = None,
    ) -> dict[str, Any]: ...

    async def emit_answer_chunk(self, chunk: str) -> dict[str, Any]: ...

    async def replace_plan(self, steps: list[PlanStep]) -> list[dict[str, Any]]: ...

    async def sync_step(
        self,
        step: PlanStep,
        *,
        started: bool = False,
        completed: bool = False,
    ) -> dict[str, Any]: ...

    async def fail(
        self,
        message: str,
        *,
        step_index: int | None = None,
        source: str = "system",
    ) -> dict[str, Any]: ...


class AgentState(TypedDict):
    user_input: str
    session_id: uuid.UUID
    message_id: uuid.UUID
    job_id: uuid.UUID
    user_id: uuid.UUID
    attachments: list[AttachmentContext]
    plan_steps: list[PlanStep]
    current_step_index: int
    replan_count: int
    messages: Annotated[list[AnyMessage], add_messages]
    step_results: Annotated[list[StepResult], operator.add]
    sandbox_id: str | None
    sandbox_client: Any | None
    sandbox_root: str
    sandbox_manager: Any
    storage: Any
    upload_service: Any
    message_status: MessageStatus
    preview_urls: list[str]
    final_answer: str | None
    event_publisher: EventPublisher
    llm_config: dict[str, Any]
    agent_config: dict[str, Any]
    multimodal_enabled: bool
    current_error: str | None


async def publish_event(
    publisher: EventPublisher,
    event: dict[str, Any],
    *,
    status: MessageStatus,
    step_index: int | None = None,
    source: str = "system",
    display_text: str | None = None,
) -> dict[str, Any]:
    return await publisher.publish(
        event,
        status=status,
        step_index=step_index,
        source=source,
        display_text=display_text,
    )