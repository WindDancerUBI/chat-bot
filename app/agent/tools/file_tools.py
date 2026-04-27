from __future__ import annotations

import os
from typing import Any

from langchain_core.tools import tool

from .common import (
    AgentToolContext,
    emit_tool_called,
    emit_tool_result,
    run_db_guarded,
    sanitize_path,
)


def build_file_tools(context: AgentToolContext) -> list[Any]:
    @tool
    async def write_file(path: str, content: str) -> dict[str, Any]:
        """向沙箱写入文本文件。"""
        target_path = sanitize_path(path, context.sandbox_root)
        await emit_tool_called(
            context,
            tool_group="file",
            tool_name="write_file",
            args={"path": target_path},
        )
        await context.sandbox.write_file(target_path, content)
        payload = {"path": target_path, "bytes": len(content.encode("utf-8"))}
        await run_db_guarded(
            context,
            context.event_publisher.publish(
                {
                    "type": "file_created",
                    "file_name": os.path.basename(target_path),
                    "file_path": target_path,
                    "file_size": payload["bytes"],
                    "step_index": context.step_index,
                },
                status="running",
                step_index=context.step_index,
                source="tool",
                display_text=f"已创建文件 {os.path.basename(target_path)}",
            ),
        )
        await emit_tool_result(
            context, tool_group="file", tool_name="write_file", result=payload
        )
        return payload

    @tool
    async def read_sandbox_file(path: str, encoding: str = "utf-8") -> dict[str, Any]:
        """读取沙箱中的文件内容。"""
        target_path = sanitize_path(path, context.sandbox_root)
        await emit_tool_called(
            context,
            tool_group="file",
            tool_name="read_sandbox_file",
            args={"path": target_path, "encoding": encoding},
        )
        content = await context.sandbox.read_file(target_path)
        payload = {
            "path": target_path,
            "content": content.decode(encoding, errors="replace"),
        }
        await emit_tool_result(
            context,
            tool_group="file",
            tool_name="read_sandbox_file",
            result={"path": target_path, "size": len(content)},
        )
        return payload

    @tool
    async def list_sandbox_files(directory: str = "/home/user") -> dict[str, Any]:
        """列出沙箱目录。"""
        target_directory = sanitize_path(directory, context.sandbox_root)
        await emit_tool_called(
            context,
            tool_group="file",
            tool_name="list_sandbox_files",
            args={"directory": target_directory},
        )
        entries = await context.sandbox.list_files(target_directory)
        payload = [
            {
                "name": entry.name,
                "path": entry.path,
                "entry_type": entry.type,
            }
            for entry in entries
        ]
        result = {
            "directory": target_directory,
            "count": len(payload),
            "entries": payload,
        }
        await emit_tool_result(
            context,
            tool_group="file",
            tool_name="list_sandbox_files",
            result={"directory": target_directory, "count": len(payload)},
        )
        return result

    return [write_file, read_sandbox_file, list_sandbox_files]
