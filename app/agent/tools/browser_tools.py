from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote_plus

import httpx
from langchain_core.tools import tool

from .common import AgentToolContext, emit_tool_called, emit_tool_result, run_db_guarded

_TAG_RE = re.compile(r"<[^>]+>")
_RESULT_BLOCK_RE = re.compile(
    r'<li\b[^>]*class=(?:"|\")[^"\']*\bb_algo\b[^"\']*(?:"|\")[^>]*>(?P<block>.*?)</li>',
    re.IGNORECASE | re.DOTALL,
)
_RESULT_LINK_RE = re.compile(
    r'<h2[^>]*>\s*<a[^>]+href=(?:"|\")(?P<href>[^"\']+)(?:"|\")[^>]*>(?P<title>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_RESULT_SNIPPET_RE = re.compile(
    r'<div[^>]*class=(?:"|\")[^"\']*\bb_caption\b[^"\']*(?:"|\")[^>]*>.*?<p[^>]*>(?P<snippet>.*?)</p>',
    re.IGNORECASE | re.DOTALL,
)
_TITLE_RE = re.compile(r"<title>(?P<title>.*?)</title>", re.IGNORECASE | re.DOTALL)


def build_browser_tools(context: AgentToolContext) -> list[Any]:
    @tool
    async def search_web(query: str, max_results: int = 5) -> dict[str, Any]:
        """搜索公开网页并返回标题、链接与摘要。"""
        await emit_tool_called(
            context,
            tool_group="browser",
            tool_name="search_web",
            args={"query": query, "max_results": max_results},
        )
        url = f"https://www.bing.com/search?q={quote_plus(query)}"
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        results = _extract_search_results(response.text, max_results=max_results)
        payload = {"query": query, "results": results}
        await emit_tool_result(
            context,
            tool_group="browser",
            tool_name="search_web",
            result=payload,
        )
        return payload

    @tool
    async def browse_web(url: str) -> dict[str, Any]:
        """抓取网页标题与正文预览。"""
        await emit_tool_called(
            context,
            tool_group="browser",
            tool_name="browse_web",
            args={"url": url},
        )
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        title_match = _TITLE_RE.search(response.text)
        text = _strip_html(response.text)
        payload = {
            "url": str(response.url),
            "title": _strip_html(title_match.group("title")) if title_match else None,
            "content": text[:4000],
        }
        await emit_tool_result(
            context,
            tool_group="browser",
            tool_name="browse_web",
            result=payload,
        )
        return payload

    @tool
    async def start_preview_server(
        command: str,
        port: int = 3000,
    ) -> dict[str, Any]:
        """在沙箱内启动预览服务，验证端口可访问，并返回可访问 URL。"""
        await emit_tool_called(
            context,
            tool_group="browser",
            tool_name="start_preview_server",
            args={"command": command, "port": port},
        )
        url = await context.sandbox.start_preview_server(port=port, command=command)
        await run_db_guarded(
            context,
            context.sandbox_manager.register_preview_sandbox(
                context.session_id,
                sandbox_id=context.sandbox.sandbox_id,
                url=url,
            ),
        )
        if url not in context.preview_urls:
            context.preview_urls.append(url)
        payload = {"url": url, "port": port, "command": command}
        await run_db_guarded(
            context,
            context.event_publisher.publish(
                {
                    "type": "preview_url",
                    "url": url,
                    "port": port,
                    "description": "网页应用预览",
                    "step_index": context.step_index,
                },
                status="running",
                step_index=context.step_index,
                source="tool",
                display_text=f"预览地址已生成：{url}",
            ),
        )
        await emit_tool_result(
            context,
            tool_group="browser",
            tool_name="start_preview_server",
            result=payload,
        )
        return payload

    return [search_web, browse_web, start_preview_server]


def _strip_html(text: str) -> str:
    return html.unescape(" ".join(_TAG_RE.sub(" ", text).split()))


def _extract_search_results(text: str, *, max_results: int) -> list[dict[str, str | None]]:
    results: list[dict[str, str | None]] = []
    for match in _RESULT_BLOCK_RE.finditer(text):
        item = _parse_result_block(match.group("block"))
        if item is None:
            continue
        results.append(item)
        if len(results) >= max_results:
            return results

    if results:
        return results

    link_matches = list(_RESULT_LINK_RE.finditer(text))
    for index, match in enumerate(link_matches):
        next_start = link_matches[index + 1].start() if index + 1 < len(link_matches) else len(text)
        snippet = _extract_first_paragraph(text[match.end() : next_start])
        title = _strip_html(match.group("title"))
        href = match.group("href")
        if not title or not href:
            continue
        results.append({"title": title, "url": href, "snippet": snippet})
        if len(results) >= max_results:
            break
    return results


def _parse_result_block(block: str) -> dict[str, str | None] | None:
    link_match = _RESULT_LINK_RE.search(block)
    if link_match is None:
        return None

    title = _strip_html(link_match.group("title"))
    href = link_match.group("href")
    if not title or not href:
        return None

    snippet_match = _RESULT_SNIPPET_RE.search(block)
    snippet = _strip_html(snippet_match.group("snippet")) if snippet_match else _extract_first_paragraph(block)
    return {"title": title, "url": href, "snippet": snippet}


def _extract_first_paragraph(text: str) -> str | None:
    paragraph_match = re.search(r"<p[^>]*>(?P<snippet>.*?)</p>", text, re.IGNORECASE | re.DOTALL)
    if paragraph_match is None:
        return None
    snippet = _strip_html(paragraph_match.group("snippet"))
    return snippet or None
