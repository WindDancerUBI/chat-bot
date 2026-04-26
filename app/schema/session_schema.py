from __future__ import annotations

from datetime import datetime
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schema.attachment_schema import AttachmentSchema


MessageStatus = Literal[
    "created",
    "queued",
    "planning",
    "running",
    "completed",
    "failed",
    "cancelled",
]


class SendMessageSchema(BaseModel):
    message: str = Field(..., min_length=1, max_length=4096, description="用户输入消息")
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, description="已上传附件 ID")


class SendMessageAcceptedSchema(BaseModel):
    session_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    job_id: uuid.UUID
    status: Literal["queued"]
    events_url: str
    stream_url: str


class CancelMessageResponseSchema(BaseModel):
    session_id: uuid.UUID
    assistant_message_id: uuid.UUID
    status: Literal["cancelled"]


class RetryMessageAcceptedSchema(BaseModel):
    session_id: uuid.UUID
    assistant_message_id: uuid.UUID
    job_id: uuid.UUID
    status: Literal["queued"]
    events_url: str
    stream_url: str


class PlanStepSchema(BaseModel):
    index: int
    title: str | None = None
    description: str
    status: str
    result_summary: str | None = None


class MessageEventSchema(BaseModel):
    id: uuid.UUID
    message_id: uuid.UUID
    step_id: uuid.UUID | None = None
    sequence: int
    type: str
    event_type: str
    source: str
    status: str
    message_status: str
    display_text: str | None = None
    event_data: dict[str, Any]
    created_at: datetime


class MessageEventsResponseSchema(BaseModel):
    message_id: uuid.UUID
    events: list[MessageEventSchema]


class CreateSessionSchema(BaseModel):
    title: str | None = Field(default=None, max_length=100, description="会话标题")


class SessionSchema(BaseModel):
    id: uuid.UUID
    title: str | None = None
    status: str
    last_message: str | None = None
    created_at: datetime
    updated_at: datetime


class SessionListResponseSchema(BaseModel):
    items: list[SessionSchema]
    total: int


class MessageDetailSchema(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str | None = None
    status: MessageStatus
    plan_steps: list[PlanStepSchema] = Field(default_factory=list)
    attachments: list[AttachmentSchema] = Field(default_factory=list)
    preview_urls: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MessageListResponseSchema(BaseModel):
    items: list[MessageDetailSchema]
    total: int
