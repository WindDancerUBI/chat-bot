from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import UUID, DateTime, ForeignKey, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .message_model import MessageModel
    from .sandbox_session_model import SandboxSessionModel
    from .user_model import UserModel
    from .workflow_job_model import WorkflowJobModel


class SessionModel(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="会话ID",
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属用户ID",
    )

    title: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="会话标题（取第一条用户消息前30字）",
    )

    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="最后一条消息时间，用于会话排序",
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

    user: Mapped["UserModel"] = relationship("UserModel", back_populates=None, lazy="noload")
    messages: Mapped[list["MessageModel"]] = relationship(
        "MessageModel",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="MessageModel.sequence",
        lazy="noload",
    )
    workflow_jobs: Mapped[list["WorkflowJobModel"]] = relationship(
        "WorkflowJobModel",
        back_populates="session",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    sandbox_session: Mapped["SandboxSessionModel | None"] = relationship(
        "SandboxSessionModel",
        back_populates="session",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="noload",
    )