from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import UUID, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .message_model import MessageModel
    from .session_model import SessionModel


class WorkflowJobModel(Base):
    __tablename__ = "workflow_jobs"
    __table_args__ = (
        Index(
            "uq_workflow_jobs_active_per_session",
            "session_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running', 'retrying')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="工作流任务ID",
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属会话ID",
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
        comment="所属 assistant 消息ID",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="queued",
        server_default="queued",
        comment="任务状态: queued | running | retrying | completed | failed | cancelled",
    )

    attempt: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
        comment="当前重试次数",
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="任务开始执行时间",
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="任务结束时间",
    )

    error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="失败摘要",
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
        back_populates="workflow_jobs",
        lazy="noload",
    )
    message: Mapped["MessageModel"] = relationship(
        "MessageModel",
        back_populates="workflow_job",
        lazy="noload",
    )