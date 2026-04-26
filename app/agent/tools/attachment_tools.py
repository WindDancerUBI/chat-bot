from __future__ import annotations

import os
from typing import Any

from langchain_core.tools import tool

from .common import AgentToolContext, emit_tool_called, emit_tool_result, resolve_attachment, run_db_guarded, sanitize_path


def build_attachment_tools(context: AgentToolContext) -> list[Any]:
    @tool
    async def read_attachment(identifier: str) -> dict[str, Any]:
        """读取上传附件的解析内容或原始文本。"""
        await emit_tool_called(context, tool_group="attachment", tool_name="read_attachment", args={"identifier": identifier})
        attachment = resolve_attachment(context.attachments, identifier)
        if attachment is None:
            raise ValueError(f"attachment not found: {identifier}")
        payload = {
            "id": attachment["id"],
            "file_name": attachment["file_name"],
            "mime_type": attachment.get("mime_type"),
            "summary": attachment.get("summary"),
            "content": attachment.get("content"),
            "storage_url": attachment["storage_url"],
        }
        await emit_tool_result(context, tool_group="attachment", tool_name="read_attachment", result={"file_name": attachment["file_name"]})
        return payload

    @tool
    async def download_attachment_to_sandbox(
        identifier: str,
        target_path: str | None = None,
    ) -> dict[str, Any]:
        """将上传附件下载到沙箱工作目录。"""
        await emit_tool_called(context, tool_group="attachment", tool_name="download_attachment_to_sandbox", args={"identifier": identifier, "target_path": target_path})
        attachment = resolve_attachment(context.attachments, identifier)
        if attachment is None:
            raise ValueError(f"attachment not found: {identifier}")
        content = await context.storage.download(attachment["storage_key"])
        file_path = sanitize_path(target_path or attachment["file_name"], context.sandbox_root)
        await context.sandbox.write_file(file_path, content)
        payload = {"path": file_path, "file_name": attachment["file_name"], "bytes": len(content)}
        await emit_tool_result(context, tool_group="attachment", tool_name="download_attachment_to_sandbox", result=payload)
        return payload

    @tool
    async def upload_sandbox_file(path: str) -> dict[str, Any]:
        """把沙箱产物上传到对象存储并落 attachments 表。"""
        target_path = sanitize_path(path, context.sandbox_root)
        await emit_tool_called(context, tool_group="attachment", tool_name="upload_sandbox_file", args={"path": target_path})
        content = await context.sandbox.read_file(target_path)
        record = await run_db_guarded(
            context,
            context.upload_service.upload_sandbox_output(
                session_id=context.session_id,
                message_id=context.message_id,
                file_name=os.path.basename(target_path),
                file_content=content,
            ),
        )
        payload = {
            "attachment_id": str(record.id),
            "file_name": record.file_name,
            "storage_url": record.storage_url,
            "storage_key": record.storage_key,
        }
        await emit_tool_result(context, tool_group="attachment", tool_name="upload_sandbox_file", result=payload)
        return payload

    @tool
    async def upload_sandbox_archive() -> dict[str, Any]:
        """上传当前沙箱快照 tar.gz。"""
        await emit_tool_called(context, tool_group="attachment", tool_name="upload_sandbox_archive", args={})
        archive_bytes = await context.sandbox.create_snapshot_archive()
        storage_url, storage_key = await context.upload_service.upload_sandbox_archive(
            session_id=context.session_id,
            message_id=context.message_id,
            archive_bytes=archive_bytes,
        )
        payload = {"storage_url": storage_url, "storage_key": storage_key}
        await emit_tool_result(context, tool_group="attachment", tool_name="upload_sandbox_archive", result=payload)
        return payload

    return [
        read_attachment,
        download_attachment_to_sandbox,
        upload_sandbox_file,
        upload_sandbox_archive,
    ]
