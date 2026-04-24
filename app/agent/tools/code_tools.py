from __future__ import annotations

from shlex import quote
from typing import Any

from langchain_core.tools import tool

from .common import AgentToolContext, emit_tool_called, emit_tool_result


def build_code_tools(context: AgentToolContext) -> list[Any]:
    @tool
    async def run_python(code: str) -> dict[str, Any]:
        """在沙箱 Jupyter 内核中执行 Python 代码。"""
        await emit_tool_called(context, tool_group="code", tool_name="run_python", args={"code": code})
        result = await context.sandbox.run_python(code)
        await emit_tool_result(context, tool_group="code", tool_name="run_python", result=result, ok=result.get("error") is None)
        return result

    @tool
    async def run_nodejs(code: str, cwd: str | None = None) -> dict[str, Any]:
        """通过 node -e 在沙箱内执行 Node.js 代码。"""
        await emit_tool_called(context, tool_group="code", tool_name="run_nodejs", args={"code": code, "cwd": cwd})
        result = await context.sandbox.run_shell(
            f"node -e {quote(code)}",
            cwd=cwd,
            timeout=120,
        )
        await emit_tool_result(context, tool_group="code", tool_name="run_nodejs", result=result, ok=result.get("exit_code") == 0)
        return result

    return [run_python, run_nodejs]