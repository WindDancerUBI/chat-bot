from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
import re
import uuid
from typing import Any

from app.agent.state import AttachmentContext, EventPublisher
from app.lib.storage.object.base import ObjectStorage
from app.sandbox.e2b_client import SandboxClient
from app.sandbox.snapshot import SandboxSessionManager
from app.service.upload_service import UploadService

_DEFAULT_SANDBOX_ROOT = "/home/user"


@dataclass(slots=True)
class AgentToolContext:
    session_id: uuid.UUID
    message_id: uuid.UUID
    step_index: int
    sandbox: SandboxClient
    sandbox_manager: SandboxSessionManager
    storage: ObjectStorage
    upload_service: UploadService
    attachments: list[AttachmentContext]
    preview_urls: list[str]
    event_publisher: EventPublisher
    sandbox_root: str = _DEFAULT_SANDBOX_ROOT
    db_lock: asyncio.Lock | None = None


def resolve_attachment(
    attachments: list[AttachmentContext],
    identifier: str,
) -> AttachmentContext | None:
    lowered = identifier.lower()
    for attachment in attachments:
        if attachment["id"] == identifier:
            return attachment
        if attachment["file_name"].lower() == lowered:
            return attachment
    return None


async def emit_tool_called(
    context: AgentToolContext,
    *,
    tool_group: str,
    tool_name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    return await run_db_guarded(
        context,
        context.event_publisher.publish(
            {
                "type": "tool_called",
                "tool_group": tool_group,
                "tool_name": tool_name,
                "step_index": context.step_index,
                "status": "running",
                "args": args,
            },
            status="running",
            step_index=context.step_index,
            source="tool",
            display_text=f"调用工具 {tool_name}",
        ),
    )


async def emit_tool_result(
    context: AgentToolContext,
    *,
    tool_group: str,
    tool_name: str,
    result: Any,
    ok: bool = True,
) -> dict[str, Any]:
    return await run_db_guarded(
        context,
        context.event_publisher.publish(
            {
                "type": "tool_result",
                "tool_group": tool_group,
                "tool_name": tool_name,
                "step_index": context.step_index,
                "status": "completed" if ok else "failed",
                "result": result,
            },
            status="running",
            step_index=context.step_index,
            source="tool",
            display_text=f"工具 {tool_name}{' 完成' if ok else ' 失败'}",
        ),
    )


async def run_db_guarded(context: AgentToolContext, awaitable):
    if context.db_lock is None:
        return await awaitable
    async with context.db_lock:
        return await awaitable


def sanitize_path(path: str, root: str = _DEFAULT_SANDBOX_ROOT) -> str:
    cleaned = re.sub(r"/+/", "/", path.strip()) or root
    if cleaned.startswith("/"):
        return cleaned
    return os.path.join(root, cleaned)
