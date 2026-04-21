from datetime import UTC, datetime
from typing import Optional
import uuid
from sqlalchemy import UUID, DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base
from pydantic import EmailStr


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="用户ID",
    )

    name: Mapped[str] = mapped_column(
        String(10), nullable=False, unique=True, comment="用户名"
    )

    email: Mapped[EmailStr] = mapped_column(
        String(50), nullable=False, unique=True, comment="邮箱"
    )

    email_verified: Mapped[bool] = mapped_column(
        nullable=False, default=False, comment="邮箱是否已验证"
    )

    password: Mapped[str] = mapped_column(String(255), nullable=False, comment="密码")

    image: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="用户头像"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        # CURRENT_TIMESTAMP(0)只精确到秒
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
