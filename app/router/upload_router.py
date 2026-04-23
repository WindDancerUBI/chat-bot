import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.handler.exception import BadRequestError, NotFoundError
from app.lib.handler.response import Response
from app.lib.storage.postgres import get_db_session
from app.model.attachment_model import AttachmentModel
from app.schema.attachment_schema import AttachmentDetailSchema, AttachmentUploadResponseSchema
from app.schema.user_schema import UserProfileSchema
from app.service.jwt_auth_service import get_auth_user
from app.service.upload_service import UploadService, get_upload_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["文件上传模块"], prefix="/upload")

# 单文件最大 50MB
_MAX_FILE_SIZE = 50 * 1024 * 1024
# 每次最多上传文件数
_MAX_FILE_COUNT = 10


@router.post(
    "",
    summary="上传用户附件（支持多文件）",
    description=(
        "上传一个或多个文件到对象存储（COS/OSS），记录到附件表。\n"
        "- 每次最多 10 个文件\n"
        "- 单文件最大 50MB\n"
        "- 拒绝可执行文件（.exe/.sh/.bat 等）\n"
        "- 需要在请求头携带 Authorization: Bearer <token>"
    ),
    response_model=Response[list[AttachmentUploadResponseSchema]],
)
async def upload_files(
    conversation_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    upload_service: Annotated[UploadService, Depends(get_upload_service)],
    files: list[UploadFile] = File(description="要上传的文件列表（最多 10 个）"),
) -> Response[list[AttachmentUploadResponseSchema]]:
    if not files:
        raise BadRequestError("至少需要上传一个文件")
    if len(files) > _MAX_FILE_COUNT:
        raise BadRequestError(f"每次最多上传 {_MAX_FILE_COUNT} 个文件")

    results: list[AttachmentUploadResponseSchema] = []
    for file in files:
        content = await file.read(_MAX_FILE_SIZE + 1)
        if len(content) > _MAX_FILE_SIZE:
            raise BadRequestError(f"文件 {file.filename!r} 大小超过限制（最大 50MB）")

        attachment = await upload_service.upload_user_file(
            user_id=current_user.id,
            conversation_id=conversation_id,
            file_name=file.filename or "unnamed",
            file_content=content,
            content_type=file.content_type,
        )
        results.append(AttachmentUploadResponseSchema.model_validate(attachment))

    return Response.ok(
        data=results,
        msg=f"上传成功，共 {len(results)} 个文件",
    )


@router.get(
    "/{attachment_id}",
    summary="获取附件详情",
    description="返回附件元信息及有效期 1 小时的预签名下载 URL。",
    response_model=Response[AttachmentDetailSchema],
)
async def get_attachment(
    attachment_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    upload_service: Annotated[UploadService, Depends(get_upload_service)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response[AttachmentDetailSchema]:
    attachment = await db.scalar(
        select(AttachmentModel).where(AttachmentModel.id == attachment_id)
    )
    if attachment is None:
        raise NotFoundError("附件不存在")

    download_url = await upload_service.get_presigned_url(attachment.storage_key)

    return Response.ok(
        data=AttachmentDetailSchema(
            **AttachmentUploadResponseSchema.model_validate(attachment).model_dump(),
            conversation_id=attachment.conversation_id,
            message_id=attachment.message_id,
            source=attachment.source,
            download_url=download_url,
        ),
        msg="获取成功",
    )
