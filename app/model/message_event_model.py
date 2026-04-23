from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING, Any
from sqlalchemy import UUID, DateTime, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .message_model import MessageModel


class MessageEventModel(Base):
    """
    消息事件表：持久化 Agent 执行过程中产生的每条 SSE 事件。

    每条记录与一次 SSE 推送对应，字段 event_data 内容与推送的 JSON 完全一致。
    通过 sequence 字段保证顺序，支持前端历史回放（方案 B）。
    """

    __tablename__ = "message_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="事件ID",
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属消息ID",
    )

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="事件类型，如 plan_created / tool_called / step_completed / completed",
    )

    event_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        comment="完整事件 JSON，内容与 SSE 推送一致",
    )

    sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="事件在本条消息内的顺序（从 1 开始单调递增）",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=text("NOW()"),
        comment="事件写入时间",
    )

    # 反向关联（可选，供 ORM 查询使用）
    message: Mapped["MessageModel"] = relationship(
        "MessageModel",
        back_populates="events",
        lazy="noload",
    )
