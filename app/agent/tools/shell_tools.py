from __future__ import annotations

from shlex import quote
from typing import Any

from langchain_core.tools import tool

from .common import AgentToolContext, emit_tool_called, emit_tool_result


def build_shell_tools(context: AgentToolContext) -> list[Any]:
    @tool
    async def run_shell(
        command: str,
        cwd: str | None = None,
        timeout: int = 120,
        background: bool = False,
    ) -> dict[str, Any]:
        """在沙箱内执行 Shell 命令。"""
        await emit_tool_called(
            context,
            tool_group="shell",
            tool_name="run_shell",
            args={"command": command, "cwd": cwd, "timeout": timeout, "background": background},
        )
        result = await context.sandbox.run_shell(
            command,
            cwd=cwd,
            timeout=timeout,
            background=background,
        )
        await emit_tool_result(
            context,
            tool_group="shell",
            tool_name="run_shell",
            result=result,
            ok=(background or result.get("exit_code") == 0),
        )
        return result

    @tool
    async def ensure_uv(cwd: str | None = None) -> dict[str, Any]:
        """确保沙箱内安装 uv。"""
        await emit_tool_called(context, tool_group="shell", tool_name="ensure_uv", args={"cwd": cwd})
        result = await context.sandbox.ensure_uv(cwd=cwd)
        await emit_tool_result(context, tool_group="shell", tool_name="ensure_uv", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def ensure_nvm(cwd: str | None = None) -> dict[str, Any]:
        """确保沙箱内安装 nvm。"""
        await emit_tool_called(context, tool_group="shell", tool_name="ensure_nvm", args={"cwd": cwd})
        result = await context.sandbox.ensure_nvm(cwd=cwd)
        await emit_tool_result(context, tool_group="shell", tool_name="ensure_nvm", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def use_python_version(version: str, cwd: str | None = None) -> dict[str, Any]:
        """安装并切换 Python 版本。"""
        await emit_tool_called(context, tool_group="shell", tool_name="use_python_version", args={"version": version, "cwd": cwd})
        result = await context.sandbox.use_python_version(version, cwd=cwd)
        await emit_tool_result(context, tool_group="shell", tool_name="use_python_version", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def use_node_version(version: str, cwd: str | None = None) -> dict[str, Any]:
        """安装并切换 Node.js 版本。"""
        await emit_tool_called(context, tool_group="shell", tool_name="use_node_version", args={"version": version, "cwd": cwd})
        result = await context.sandbox.use_node_version(version, cwd=cwd)
        await emit_tool_result(context, tool_group="shell", tool_name="use_node_version", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def get_runtime_versions(cwd: str | None = None) -> dict[str, Any]:
        """查看当前 Python / Node.js / npm / uv 版本。"""
        await emit_tool_called(context, tool_group="shell", tool_name="get_runtime_versions", args={"cwd": cwd})
        result = await context.sandbox.get_runtime_versions(cwd=cwd)
        await emit_tool_result(context, tool_group="shell", tool_name="get_runtime_versions", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def install_python_packages(
        packages: list[str],
        cwd: str | None = None,
    ) -> dict[str, Any]:
        """使用 uv pip 在沙箱中安装 Python 依赖。"""
        await emit_tool_called(context, tool_group="shell", tool_name="install_python_packages", args={"packages": packages, "cwd": cwd})
        safe_packages = " ".join(quote(package) for package in packages)
        result = await context.sandbox.run_shell(
            f"uv pip install {safe_packages}",
            cwd=cwd,
            timeout=600,
        )
        await emit_tool_result(context, tool_group="shell", tool_name="install_python_packages", result=result, ok=result.get("exit_code") == 0)
        return result

    @tool
    async def install_node_packages(
        package_manager: str = "npm",
        cwd: str | None = None,
    ) -> dict[str, Any]:
        """在沙箱中安装 Node.js 项目依赖。"""
        await emit_tool_called(context, tool_group="shell", tool_name="install_node_packages", args={"package_manager": package_manager, "cwd": cwd})
        install_command = "pnpm install" if package_manager == "pnpm" else "npm install"
        result = await context.sandbox.run_shell(
            install_command,
            cwd=cwd,
            timeout=1200,
        )
        await emit_tool_result(context, tool_group="shell", tool_name="install_node_packages", result=result, ok=result.get("exit_code") == 0)
        return result

    return [
        run_shell,
        ensure_uv,
        ensure_nvm,
        use_python_version,
        use_node_version,
        get_runtime_versions,
        install_python_packages,
        install_node_packages,
    ]