from datetime import UTC, datetime
import uuid
from typing import TYPE_CHECKING
from sqlalchemy import UUID, DateTime, ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .conversation_model import ConversationModel


class SandboxSessionModel(Base):
    __tablename__ = "sandbox_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="记录ID",
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
        comment="所属会话ID（一个会话对应一条沙箱记录）",
    )

    sandbox_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        comment="当前活跃的 E2B sandbox ID",
    )

    snapshot_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="最新沙箱快照归档 URL（COS/OSS）",
    )

    snapshot_key: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="快照对象存储 Key",
    )

    preview_sandbox_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        comment="正在预览的长驻 E2B sandbox ID",
    )

    preview_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="当前有效的沙箱预览 URL",
    )

    preview_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="预览沙箱过期时间",
    )

    last_active_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="沙箱最后活跃时间",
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
        back_populates=None,
        lazy="noload",
    )
