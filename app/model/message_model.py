from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING, Any
from sqlalchemy import UUID, DateTime, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .conversation_model import ConversationModel
    from .attachment_model import AttachmentModel
    from .message_event_model import MessageEventModel


class MessageModel(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="消息ID",
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属会话ID",
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment="消息角色: user | assistant",
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="消息文本内容",
    )

    plan_steps: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="本轮规划的步骤列表（仅 assistant 消息）",
    )

    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="工具调用记录列表",
    )

    preview_urls: Mapped[list[str] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="本次执行产生的沙箱预览URL列表",
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="消息状态: pending | running | completed | error",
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
    conversation: Mapped["ConversationModel"] = relationship(
        "ConversationModel",
        back_populates="messages",
        lazy="noload",
    )
    attachments: Mapped[list["AttachmentModel"]] = relationship(
        "AttachmentModel",
        back_populates="message",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    events: Mapped[list["MessageEventModel"]] = relationship(
        "MessageEventModel",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="MessageEventModel.sequence",
        lazy="noload",
    )
