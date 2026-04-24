from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import UUID, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .attachment_model import AttachmentModel
    from .message_event_model import MessageEventModel
    from .message_step_model import MessageStepModel
    from .session_model import SessionModel
    from .workflow_job_model import WorkflowJobModel


class MessageModel(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_message_session_sequence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="消息ID",
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属会话ID",
    )

    reply_to_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="关联的上一条消息ID（assistant 通常指向 user 消息）",
    )

    sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="消息在会话内的顺序号",
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment="消息角色: user | assistant | system",
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="消息文本内容；assistant 为最终回答，user 为原始输入",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="created",
        server_default="created",
        comment="消息状态: created | queued | planning | running | completed | failed | cancelled",
    )

    current_step_index: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="当前执行到的步骤序号（1-based）",
    )

    total_steps: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="当前消息的总步骤数",
    )

    error_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="失败摘要或最后错误信息",
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="后台执行开始时间",
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="后台执行结束时间",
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

    session: Mapped["SessionModel"] = relationship(
        "SessionModel",
        back_populates="messages",
        lazy="noload",
    )
    parent_message: Mapped["MessageModel | None"] = relationship(
        "MessageModel",
        remote_side="MessageModel.id",
        back_populates="replies",
        lazy="noload",
    )
    replies: Mapped[list["MessageModel"]] = relationship(
        "MessageModel",
        back_populates="parent_message",
        lazy="noload",
    )
    attachments: Mapped[list["AttachmentModel"]] = relationship(
        "AttachmentModel",
        back_populates="message",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    steps: Mapped[list["MessageStepModel"]] = relationship(
        "MessageStepModel",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="MessageStepModel.step_index",
        lazy="noload",
    )
    events: Mapped[list["MessageEventModel"]] = relationship(
        "MessageEventModel",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="MessageEventModel.sequence",
        lazy="noload",
    )
    workflow_job: Mapped["WorkflowJobModel | None"] = relationship(
        "WorkflowJobModel",
        back_populates="message",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="noload",
    )
