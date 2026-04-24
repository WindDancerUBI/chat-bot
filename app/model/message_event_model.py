from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import UUID, BigInteger, DateTime, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .message_model import MessageModel
    from .message_step_model import MessageStepModel


class MessageEventModel(Base):
    __tablename__ = "message_events"
    __table_args__ = (
        UniqueConstraint("message_id", "sequence", name="uq_message_event_sequence"),
    )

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

    step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("message_steps.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="关联步骤ID（可空）",
    )

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="事件类型，如 queued / tool_called / agent_note / step_completed / completed",
    )

    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        comment="事件来源：planner | executor | tool | assistant | system",
    )

    message_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment="事件产生时的消息状态快照",
    )

    display_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="中间区域可直接展示的摘要文案",
    )

    event_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        comment="完整事件 JSON，内容与 SSE 推送一致",
    )

    sequence: Mapped[int] = mapped_column(
        BigInteger,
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

    message: Mapped["MessageModel"] = relationship(
        "MessageModel",
        back_populates="events",
        lazy="noload",
    )
    step: Mapped["MessageStepModel | None"] = relationship(
        "MessageStepModel",
        back_populates="events",
        lazy="noload",
    )
