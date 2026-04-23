import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class AttachmentSchema(BaseModel):
    """附件详情响应体"""

    id: uuid.UUID = Field(..., description="附件 ID")
    conversation_id: uuid.UUID = Field(..., description="所属会话 ID")
    message_id: uuid.UUID | None = Field(None, description="关联消息 ID（上传时为空）")
    file_name: str = Field(..., description="文件名")
    file_size: int | None = Field(None, description="文件大小（字节）")
    mime_type: str | None = Field(None, description="MIME 类型")
    storage_url: str = Field(..., description="对象存储公共访问 URL")
    source: str = Field(..., description="来源：upload | sandbox")
    created_at: datetime = Field(..., description="上传时间")

    model_config = {"from_attributes": True}


class AttachmentUploadResponseSchema(BaseModel):
    """文件上传接口响应体"""

    id: uuid.UUID = Field(..., description="附件 ID")
    file_name: str = Field(..., description="文件名")
    file_size: int | None = Field(None, description="文件大小（字节）")
    mime_type: str | None = Field(None, description="MIME 类型")
    storage_url: str = Field(..., description="对象存储公共访问 URL")
    created_at: datetime = Field(..., description="上传时间")

    model_config = {"from_attributes": True}


class AttachmentDetailSchema(AttachmentSchema):
    """附件详情（含预签名下载 URL）"""

    download_url: str = Field(..., description="预签名下载 URL（有效期 1 小时）")
