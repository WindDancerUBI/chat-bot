import mimetypes
import os
import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.storage.postgres import get_db_session
from app.model.attachment_model import AttachmentModel
from app.lib.storage.object import get_storage_client
from app.lib.storage.object.base import ObjectStorage

# 拒绝上传的危险 MIME 类型
_BLOCKED_MIME_TYPES: frozenset[str] = frozenset(
    {
        "application/x-executable",
        "application/x-sh",
        "application/x-shellscript",
        "text/x-shellscript",
        "application/x-msdownload",
        "application/x-msdos-program",
        "application/x-bat",
    }
)

# 拒绝上传的危险扩展名
_BLOCKED_EXTENSIONS: frozenset[str] = frozenset(
    {".exe", ".sh", ".bat", ".cmd", ".com", ".msi", ".vbs", ".ps1", ".jar"}
)


def _sanitize_filename(name: str) -> str:
    """清理文件名：去除路径分隔符、防止路径穿越"""
    return os.path.basename(name).replace("..", "").strip() or "unnamed"


def _validate_upload(file_name: str, content_type: str | None) -> None:
    """校验文件名扩展名和 MIME 类型，拒绝危险文件"""
    ext = os.path.splitext(file_name)[1].lower()
    if ext in _BLOCKED_EXTENSIONS:
        from app.lib.handler.exception import BadRequestError

        raise BadRequestError(f"不支持上传此类型的文件（{ext}）")

    if content_type and content_type.lower() in _BLOCKED_MIME_TYPES:
        from app.lib.handler.exception import BadRequestError

        raise BadRequestError(f"不支持上传此 MIME 类型的文件（{content_type}）")


class UploadService:
    """处理文件上传：保存到对象存储（COS/OSS），记录到 attachments 表"""

    def __init__(self, db: AsyncSession, storage: ObjectStorage) -> None:
        self._db = db
        self._storage = storage

    async def upload_user_file(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        file_name: str,
        file_content: bytes,
        content_type: str | None = None,
    ) -> AttachmentModel:
        """
        用户上传附件流程：
        1. 校验文件名/MIME 类型
        2. 生成存储 Key
        3. 上传到 COS/OSS
        4. 写入 attachments 表
        """
        if not content_type:
            content_type, _ = mimetypes.guess_type(file_name)
            content_type = content_type or "application/octet-stream"

        safe_name = _sanitize_filename(file_name)
        _validate_upload(safe_name, content_type)

        key = f"uploads/{user_id}/{conversation_id}/{uuid.uuid4()}_{safe_name}"
        url = await self._storage.upload(key=key, data=file_content, content_type=content_type)

        attachment = AttachmentModel(
            conversation_id=conversation_id,
            file_name=safe_name,
            file_size=len(file_content),
            mime_type=content_type,
            storage_url=url,
            storage_key=key,
            source="upload",
        )
        self._db.add(attachment)
        await self._db.commit()
        await self._db.refresh(attachment)
        return attachment

    async def upload_sandbox_output(
        self,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        file_name: str,
        file_content: bytes,
        content_type: str | None = None,
    ) -> AttachmentModel:
        """上传沙箱产出的单个文件"""
        if not content_type:
            content_type, _ = mimetypes.guess_type(file_name)
            content_type = content_type or "application/octet-stream"

        safe_name = _sanitize_filename(file_name)
        key = f"sandbox-outputs/{conversation_id}/{message_id}/{safe_name}"
        url = await self._storage.upload(key=key, data=file_content, content_type=content_type)

        attachment = AttachmentModel(
            conversation_id=conversation_id,
            message_id=message_id,
            file_name=safe_name,
            file_size=len(file_content),
            mime_type=content_type,
            storage_url=url,
            storage_key=key,
            source="sandbox",
        )
        self._db.add(attachment)
        await self._db.commit()
        await self._db.refresh(attachment)
        return attachment

    async def upload_sandbox_archive(
        self,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        archive_bytes: bytes,
    ) -> tuple[str, str]:
        """
        上传沙箱完整快照 tar.gz（用于跨消息恢复沙箱状态）。

        :return: (public_url, storage_key)
        """
        key = f"sandbox-snapshots/{conversation_id}/{message_id}/snapshot.tar.gz"
        url = await self._storage.upload(
            key=key,
            data=archive_bytes,
            content_type="application/gzip",
        )
        return url, key

    async def get_presigned_url(self, storage_key: str, expires_in: int = 3600) -> str:
        """为指定对象生成预签名下载 URL"""
        return await self._storage.generate_presigned_url(storage_key, expires_in)


def get_upload_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> UploadService:
    return UploadService(db=db, storage=get_storage_client())
