from datetime import datetime
import uuid
from typing import TYPE_CHECKING
from sqlalchemy import UUID, BigInteger, DateTime, ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .conversation_model import ConversationModel
    from .message_model import MessageModel


class AttachmentModel(Base):
    __tablename__ = "attachments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid7,
        index=True,
        comment="附件ID",
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属会话ID",
    )

    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="关联消息ID（可空，沙箱快照不绑定具体消息）",
    )

    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="文件名",
    )

    file_size: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        comment="文件大小（字节）",
    )

    mime_type: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        comment="MIME 类型",
    )

    storage_url: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="COS/OSS 完整访问 URL",
    )

    storage_key: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="对象存储 Key（用于删除/下载）",
    )

    source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="upload",
        server_default="upload",
        comment="来源: upload（用户上传）| sandbox（沙箱产物）",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP(0)"),
        comment="创建时间",
    )

    # 关联关系
    conversation: Mapped["ConversationModel"] = relationship(
        "ConversationModel",
        back_populates=None,
        lazy="noload",
    )
    message: Mapped["MessageModel | None"] = relationship(
        "MessageModel",
        back_populates="attachments",
        lazy="noload",
    )
