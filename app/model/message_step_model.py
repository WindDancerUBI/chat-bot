from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import UUID, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .message_event_model import MessageEventModel
    from .message_model import MessageModel


class MessageStepModel(Base):
    __tablename__ = "message_steps"
    __table_args__ = (
        UniqueConstraint("message_id", "step_index", name="uq_message_step_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="步骤ID",
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属消息ID",
    )

    step_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="步骤序号（从 1 开始）",
    )

    title: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="步骤标题",
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="步骤描述",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="步骤状态: pending | running | completed | failed | skipped",
    )

    result_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="步骤执行结果摘要",
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="步骤开始时间",
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="步骤完成时间",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP(0)"),
        comment="创建时间",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        onupdate=lambda: datetime.now(UTC),
        server_default=text("CURRENT_TIMESTAMP(0)"),
        comment="更新时间",
    )

    message: Mapped["MessageModel"] = relationship(
        "MessageModel",
        back_populates="steps",
        lazy="noload",
    )
    events: Mapped[list["MessageEventModel"]] = relationship(
        "MessageEventModel",
        back_populates="step",
        order_by="MessageEventModel.sequence",
        lazy="noload",
    )