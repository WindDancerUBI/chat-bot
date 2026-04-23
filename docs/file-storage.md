# 文件存储方案设计文档

## 1. 概述

系统需要处理两类文件：
1. **用户上传的附件**：用户在对话中上传的文件（图片、PDF、数据文件等）
2. **沙箱产物**：Agent 执行过程中在 E2B 沙箱生成的文件（代码、网页、数据等）

两类文件统一存储到对象存储（腾讯 COS 或阿里 OSS），记录到数据库 `attachments` 表。

---

## 2. 存储抽象接口

```python
# app/storage/base.py

from abc import ABC, abstractmethod

class ObjectStorage(ABC):
    """对象存储抽象接口，支持 COS/OSS 无缝切换"""

    @abstractmethod
    async def upload(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        """
        上传文件，返回可访问的公共 URL。
        key：对象存储中的路径，如 "uploads/user-id/filename.pdf"
        """
        ...

    @abstractmethod
    async def download(self, key: str) -> bytes:
        """根据 key 下载文件，返回字节流"""
        ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """删除对象"""
        ...

    @abstractmethod
    async def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """
        生成预签名下载 URL（用于私有桶的临时访问）。
        expires_in：有效期（秒）
        """
        ...
```

---

## 3. 腾讯 COS 实现

```python
# app/storage/cos_storage.py

from qcloud_cos import CosConfig, CosS3Client
from app.storage.base import ObjectStorage
import asyncio
from functools import partial

class COSStorage(ObjectStorage):
    def __init__(self, secret_id: str, secret_key: str, region: str, bucket: str):
        config = CosConfig(
            Region=region,
            SecretId=secret_id,
            SecretKey=secret_key,
        )
        self._client = CosS3Client(config)
        self._bucket = bucket
        self._region = region

    async def upload(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(
                self._client.put_object,
                Bucket=self._bucket,
                Body=data,
                Key=key,
                ContentType=content_type,
            )
        )
        return f"https://{self._bucket}.cos.{self._region}.myqcloud.com/{key}"

    async def download(self, key: str) -> bytes:
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            partial(self._client.get_object, Bucket=self._bucket, Key=key)
        )
        return response["Body"].get_raw_stream().read()

    async def delete(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(self._client.delete_object, Bucket=self._bucket, Key=key)
        )

    async def generate_presigned_url(self, key: str, expires_in: int = 3600) -> str:
        loop = asyncio.get_event_loop()
        url = await loop.run_in_executor(
            None,
            partial(
                self._client.get_presigned_url,
                Method="GET",
                Bucket=self._bucket,
                Key=key,
                Expired=expires_in,
            )
        )
        return url
```

---

## 4. 阿里 OSS 实现

```python
# app/storage/oss_storage.py

import alibabacloud_oss_v2 as oss2
from oss2.credentials import StaticCredentialsProvider
from app.storage.base import ObjectStorage
import asyncio
from functools import partial
import io

class OSSStorage(ObjectStorage):
    def __init__(self, access_key_id: str, access_key_secret: str, endpoint: str, bucket: str):
        auth = oss2.Auth(access_key_id, access_key_secret)
        self._bucket_name = bucket
        self._endpoint = endpoint
        self._bucket = oss2.Bucket(auth, endpoint, bucket)

    async def upload(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        loop = asyncio.get_event_loop()
        headers = {"Content-Type": content_type}
        await loop.run_in_executor(
            None,
            partial(self._bucket.put_object, key, data, headers=headers)
        )
        return f"https://{self._bucket_name}.{self._endpoint}/{key}"

    async def download(self, key: str) -> bytes:
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            partial(self._bucket.get_object, key)
        )
        return result.read()

    async def delete(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(self._bucket.delete_object, key)
        )

    async def generate_presigned_url(self, key: str, expires_in: int = 3600) -> str:
        loop = asyncio.get_event_loop()
        url = await loop.run_in_executor(
            None,
            partial(self._bucket.sign_url, "GET", key, expires_in)
        )
        return url
```

---

## 5. 存储工厂

```python
# app/storage/__init__.py

from app.storage.base import ObjectStorage
from app.lib.config.settings import get_settings
from functools import lru_cache

@lru_cache(maxsize=1)
def get_storage_client() -> ObjectStorage:
    """根据配置返回对应的存储客户端（单例）"""
    settings = get_settings()
    backend = settings.STORAGE_BACKEND.lower()

    if backend == "cos":
        from app.storage.cos_storage import COSStorage
        return COSStorage(
            secret_id=settings.COS_SECRET_ID,
            secret_key=settings.COS_SECRET_KEY,
            region=settings.COS_REGION,
            bucket=settings.COS_BUCKET,
        )
    elif backend == "oss":
        from app.storage.oss_storage import OSSStorage
        return OSSStorage(
            access_key_id=settings.OSS_ACCESS_KEY_ID,
            access_key_secret=settings.OSS_ACCESS_KEY_SECRET,
            endpoint=settings.OSS_ENDPOINT,
            bucket=settings.OSS_BUCKET,
        )
    else:
        raise ValueError(f"不支持的存储后端: {backend}，请设置 STORAGE_BACKEND=cos 或 oss")
```

---

## 6. 上传服务

```python
# app/service/upload_service.py

import uuid
import mimetypes
from app.storage import get_storage_client
from app.model.attachment_model import AttachmentModel
from sqlalchemy.ext.asyncio import AsyncSession

class UploadService:
    """处理用户文件上传，保存到 COS/OSS，记录到数据库"""

    def __init__(self, db: AsyncSession):
        self._db = db
        self._storage = get_storage_client()

    async def upload_user_file(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        file_name: str,
        file_content: bytes,
        content_type: str | None = None,
    ) -> AttachmentModel:
        """
        上传用户附件流程：
        1. 生成存储 Key（路径）
        2. 上传到 COS/OSS
        3. 记录到 attachments 表
        4. 返回 AttachmentModel
        """
        if not content_type:
            content_type, _ = mimetypes.guess_type(file_name)
            content_type = content_type or "application/octet-stream"

        # 防止路径穿越，清理文件名
        safe_name = _sanitize_filename(file_name)
        key = f"uploads/{user_id}/{conversation_id}/{uuid.uuid7()}_{safe_name}"

        url = await self._storage.upload(
            key=key,
            data=file_content,
            content_type=content_type,
        )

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
        """上传沙箱产出文件（单个文件）"""
        if not content_type:
            content_type, _ = mimetypes.guess_type(file_name)
            content_type = content_type or "application/octet-stream"

        safe_name = _sanitize_filename(file_name)
        key = f"sandbox-outputs/{conversation_id}/{message_id}/{safe_name}"

        url = await self._storage.upload(
            key=key,
            data=file_content,
            content_type=content_type,
        )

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
    ) -> str:
        """上传沙箱完整快照 tar.gz，返回 URL（用于跨消息恢复）"""
        key = f"sandbox-snapshots/{conversation_id}/{message_id}/snapshot.tar.gz"
        url = await self._storage.upload(
            key=key,
            data=archive_bytes,
            content_type="application/gzip",
        )
        return url, key


def _sanitize_filename(name: str) -> str:
    """清理文件名，防止路径穿越攻击"""
    import os
    return os.path.basename(name).replace("..", "").strip()
```

---

## 7. 对象存储目录结构

```
{bucket}/
├── uploads/
│   └── {user_id}/
│       └── {conversation_id}/
│           └── {uuid}_{filename}          # 用户上传附件
│
├── sandbox-outputs/
│   └── {conversation_id}/
│       └── {message_id}/
│           ├── index.html                  # 单个沙箱产物文件
│           ├── style.css
│           └── main.js
│
└── sandbox-snapshots/
    └── {conversation_id}/
        └── {message_id}/
            └── snapshot.tar.gz             # 完整沙箱快照（跨消息恢复用）
```

---

## 8. 文件大小限制

| 文件类型 | 最大大小 | 说明 |
|---------|---------|------|
| 用户上传附件 | 50 MB | 单文件限制 |
| 沙箱单个产物 | 100 MB | 单文件限制 |
| 沙箱快照 | 500 MB | 完整工作目录打包 |

---

## 9. 安全注意事项

1. **文件名清理**：所有上传的文件名必须通过 `_sanitize_filename` 处理，防止路径穿越
2. **MIME 类型验证**：用户上传时验证 Content-Type，拒绝可执行文件（`.exe`, `.sh` 等）
3. **大小限制**：在 FastAPI 路由层设置 `max_size` 限制
4. **私有桶**：建议使用私有桶 + 预签名 URL，避免文件 URL 泄露
5. **存储 Key 隔离**：每个用户/会话的文件隔离存储，防止跨用户访问

```python
# 建议在路由中限制上传大小
from fastapi import UploadFile, File, HTTPException

@router.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    current_user = Depends(get_current_user),
):
    MAX_SIZE = 50 * 1024 * 1024  # 50MB
    content = await file.read(MAX_SIZE + 1)
    if len(content) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="文件大小超过限制（最大 50MB）")

    # 验证 MIME 类型（拒绝危险类型）
    BLOCKED_TYPES = {"application/x-executable", "application/x-sh", "text/x-shellscript"}
    if file.content_type in BLOCKED_TYPES:
        raise HTTPException(status_code=400, detail="不支持上传此类型的文件")
    ...
```

---

## 10. 跨消息文件访问

当用户在后续消息中需要继续处理之前的文件时：

1. 前端不需要重新上传文件，只需传 `attachment_ids`
2. 后端从 `attachments` 表查询 URL
3. Agent 通过 `read_attachment` 工具，使用预签名 URL 下载内容传给 LLM
4. 沙箱产物通过快照恢复，无需重新下载单个文件

```python
# app/agent/tools/file_tools.py

@tool
async def read_attachment(attachment_id: str) -> str:
    """
    读取用户上传的附件内容。
    attachment_id：附件 UUID
    返回文件内容（文本文件）或描述（二进制文件）
    """
    attachment = await get_attachment(attachment_id, db)
    storage = get_storage_client()
    content = await storage.download(attachment.storage_key)

    # 文本类型直接返回
    if attachment.mime_type and attachment.mime_type.startswith("text/"):
        return content.decode("utf-8", errors="replace")

    # PDF、图片等返回描述
    return f"[二进制文件: {attachment.file_name}, 大小: {len(content)} bytes, 类型: {attachment.mime_type}]"
```
