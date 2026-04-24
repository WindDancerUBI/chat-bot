from __future__ import annotations

from typing import Any

from .attachment_tools import build_attachment_tools
from .browser_tools import build_browser_tools
from .code_tools import build_code_tools
from .common import AgentToolContext
from .file_tools import build_file_tools
from .shell_tools import build_shell_tools


def build_tools(context: AgentToolContext) -> list[Any]:
    return [
        *build_browser_tools(context),
        *build_shell_tools(context),
        *build_code_tools(context),
        *build_file_tools(context),
        *build_attachment_tools(context),
    ]


__all__ = ["AgentToolContext", "build_tools"]