from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING
from sqlalchemy import UUID, DateTime, ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .user_model import UserModel
    from .message_model import MessageModel


class ConversationModel(Base):
    __tablename__ = "conversations"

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
        comment="会话标题（取第一条消息前30字）",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="idle",
        server_default="idle",
        comment="会话状态: idle | running | completed | error",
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

    # 关联关系
    user: Mapped["UserModel"] = relationship("UserModel", back_populates=None, lazy="noload")
    messages: Mapped[list["MessageModel"]] = relationship(
        "MessageModel",
        back_populates="conversation",
        cascade="all, delete-orphan",
        lazy="noload",
    )
