from __future__ import annotations

import importlib

import pytest

from test.phase4_helpers import (
    FakeEventPublisher,
    FakeSandbox,
    FakeSandboxManager,
    FakeStorage,
    FakeUploadService,
    make_attachment,
    make_state,
)

common_module = importlib.import_module("app.agent.tools.common")
browser_tools_module = importlib.import_module("app.agent.tools.browser_tools")
shell_tools_module = importlib.import_module("app.agent.tools.shell_tools")
code_tools_module = importlib.import_module("app.agent.tools.code_tools")
file_tools_module = importlib.import_module("app.agent.tools.file_tools")
attachment_tools_module = importlib.import_module("app.agent.tools.attachment_tools")


class _FakeResponse:
    def __init__(self, text: str, url: str = "https://example.com/page") -> None:
        self.text = text
        self.url = url

    def raise_for_status(self) -> None:
        return None


class _FakeAsyncClient:
    def __init__(self, *, response_text: str) -> None:
        self._response_text = response_text

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str):
        return _FakeResponse(self._response_text, url=url)


def _make_tool_context(**overrides):
    state = make_state(**overrides)
    return common_module.AgentToolContext(
        session_id=state["session_id"],
        message_id=state["message_id"],
        step_index=1,
        sandbox=state["sandbox_manager"].sandbox,
        sandbox_manager=state["sandbox_manager"],
        storage=state["storage"],
        upload_service=state["upload_service"],
        attachments=state["attachments"],
        preview_urls=state["preview_urls"],
        event_publisher=state["event_publisher"],
        sandbox_root=state["sandbox_root"],
    )


@pytest.mark.asyncio
async def test_common_helpers_resolve_attachment_and_emit_events() -> None:
    publisher = FakeEventPublisher()
    context = _make_tool_context(
        attachments=[make_attachment(file_name="Report.csv")],
        event_publisher=publisher,
    )

    found = common_module.resolve_attachment(context.attachments, "report.csv")
    assert found is not None
    assert common_module.sanitize_path("src//app.tsx") == "/home/user/src/app.tsx"

    await common_module.emit_tool_called(
        context,
        tool_group="browser",
        tool_name="search_web",
        args={"query": "react"},
    )
    await common_module.emit_tool_result(
        context,
        tool_group="browser",
        tool_name="search_web",
        result={"ok": True},
        ok=True,
    )

    assert publisher.events[0]["event"]["type"] == "tool_called"
    assert publisher.events[1]["event"]["type"] == "tool_result"


@pytest.mark.asyncio
async def test_browser_tools_search_and_preview(monkeypatch) -> None:
    html = (
        "<html><title>Demo</title><body>"
        '<li class="b_algo"><h2 class=""><a target="_blank" href="https://a.example.com">React App</a></h2>'
        '<div class="b_caption"><p>Build modern user interfaces.</p></div></li>'
        "<p>Hello world</p></body></html>"
    )
    monkeypatch.setattr(
        browser_tools_module.httpx,
        "AsyncClient",
        lambda **_kwargs: _FakeAsyncClient(response_text=html),
    )

    publisher = FakeEventPublisher()
    sandbox_manager = FakeSandboxManager(FakeSandbox())
    context = _make_tool_context(
        event_publisher=publisher,
        sandbox_manager=sandbox_manager,
        preview_urls=[],
    )
    search_web, browse_web, start_preview_server = (
        browser_tools_module.build_browser_tools(context)
    )

    search_result = await search_web.ainvoke({"query": "react", "max_results": 1})
    browse_result = await browse_web.ainvoke({"url": "https://example.com"})
    preview_result = await start_preview_server.ainvoke(
        {"command": "npm run dev", "port": 3000}
    )

    assert search_result["results"][0]["title"] == "React App"
    assert search_result["results"][0]["snippet"] == "Build modern user interfaces."
    assert browse_result["title"] == "Demo"
    assert preview_result["url"] == "https://preview.example.com"
    assert context.preview_urls == ["https://preview.example.com"]
    assert (
        sandbox_manager.preview_registrations[0]["url"] == "https://preview.example.com"
    )
    assert any(event["event"]["type"] == "preview_url" for event in publisher.events)


@pytest.mark.asyncio
async def test_browser_tools_search_falls_back_to_loose_bing_parse(monkeypatch) -> None:
    html = (
        "<html><body>"
        '<section><h2><a href="https://fallback.example.com">Fallback Result</a></h2>'
        "<p>Fallback snippet from a looser Bing layout.</p></section>"
        "</body></html>"
    )
    monkeypatch.setattr(
        browser_tools_module.httpx,
        "AsyncClient",
        lambda **_kwargs: _FakeAsyncClient(response_text=html),
    )

    context = _make_tool_context(
        event_publisher=FakeEventPublisher(),
        sandbox_manager=FakeSandboxManager(FakeSandbox()),
        preview_urls=[],
    )
    search_web, _, _ = browser_tools_module.build_browser_tools(context)

    result = await search_web.ainvoke({"query": "react", "max_results": 1})

    assert result["results"] == [
        {
            "title": "Fallback Result",
            "url": "https://fallback.example.com",
            "snippet": "Fallback snippet from a looser Bing layout.",
        }
    ]


@pytest.mark.asyncio
async def test_shell_and_code_tools_proxy_to_sandbox() -> None:
    sandbox = FakeSandbox()
    sandbox.run_shell_results["echo ok"] = {
        "stdout": "ok",
        "stderr": "",
        "exit_code": 0,
    }
    publisher = FakeEventPublisher()
    context = _make_tool_context(
        event_publisher=publisher,
        sandbox_manager=FakeSandboxManager(sandbox),
    )
    context = common_module.AgentToolContext(
        session_id=context.session_id,
        message_id=context.message_id,
        step_index=context.step_index,
        sandbox=sandbox,
        sandbox_manager=context.sandbox_manager,
        storage=context.storage,
        upload_service=context.upload_service,
        attachments=context.attachments,
        preview_urls=context.preview_urls,
        event_publisher=context.event_publisher,
        sandbox_root=context.sandbox_root,
    )

    shell_tools = shell_tools_module.build_shell_tools(context)
    code_tools = code_tools_module.build_code_tools(context)

    run_shell = shell_tools[0]
    ensure_uv = shell_tools[1]
    install_node_packages = shell_tools[-1]
    run_python = code_tools[0]
    run_nodejs = code_tools[1]

    shell_result = await run_shell.ainvoke({"command": "echo ok"})
    uv_result = await ensure_uv.ainvoke({})
    node_install_result = await install_node_packages.ainvoke(
        {"package_manager": "pnpm", "cwd": "/home/user/app"}
    )
    python_result = await run_python.ainvoke({"code": "print('ok')"})
    node_result = await run_nodejs.ainvoke(
        {"code": "console.log('ok')", "cwd": "/home/user/app"}
    )

    assert shell_result["stdout"] == "ok"
    assert uv_result["exit_code"] == 0
    assert node_install_result["exit_code"] == 0
    assert python_result["error"] is None
    assert node_result["exit_code"] == 0


@pytest.mark.asyncio
async def test_file_tools_read_write_and_list() -> None:
    sandbox = FakeSandbox()
    publisher = FakeEventPublisher()
    context = _make_tool_context(
        event_publisher=publisher,
        sandbox_manager=FakeSandboxManager(sandbox),
    )
    context = common_module.AgentToolContext(
        session_id=context.session_id,
        message_id=context.message_id,
        step_index=context.step_index,
        sandbox=sandbox,
        sandbox_manager=context.sandbox_manager,
        storage=context.storage,
        upload_service=context.upload_service,
        attachments=context.attachments,
        preview_urls=context.preview_urls,
        event_publisher=context.event_publisher,
        sandbox_root=context.sandbox_root,
    )
    write_file, read_file, list_files = file_tools_module.build_file_tools(context)

    write_result = await write_file.ainvoke(
        {"path": "src/index.ts", "content": "hello"}
    )
    read_result = await read_file.ainvoke({"path": "src/index.ts"})
    list_result = await list_files.ainvoke({"directory": "/home/user/src"})

    assert write_result["path"] == "/home/user/src/index.ts"
    assert read_result["content"] == "hello"
    assert list_result == {
        "directory": "/home/user/src",
        "count": 1,
        "entries": [
            {
                "name": "index.ts",
                "path": "/home/user/src/index.ts",
                "entry_type": "file",
            }
        ],
    }
    assert [event["event"]["type"] for event in publisher.events[:3]] == [
        "tool_called",
        "file_created",
        "tool_result",
    ]


@pytest.mark.asyncio
async def test_attachment_tools_cover_read_download_and_upload() -> None:
    sandbox = FakeSandbox()
    storage = FakeStorage({"uploads/demo/report.txt": b"report-body"})
    upload_service = FakeUploadService()
    attachment = make_attachment(
        file_name="report.txt",
        mime_type="text/plain",
        storage_key="uploads/demo/report.txt",
        content="report-body",
        summary="report summary",
    )
    context = _make_tool_context(
        attachments=[attachment],
        sandbox_manager=FakeSandboxManager(sandbox),
        storage=storage,
        upload_service=upload_service,
        event_publisher=FakeEventPublisher(),
    )
    context = common_module.AgentToolContext(
        session_id=context.session_id,
        message_id=context.message_id,
        step_index=context.step_index,
        sandbox=sandbox,
        sandbox_manager=context.sandbox_manager,
        storage=storage,
        upload_service=upload_service,
        attachments=context.attachments,
        preview_urls=context.preview_urls,
        event_publisher=context.event_publisher,
        sandbox_root=context.sandbox_root,
    )

    sandbox.files["/home/user/dist/app.js"] = b"compiled-js"
    tools = attachment_tools_module.build_attachment_tools(context)
    read_attachment = tools[0]
    download_attachment = tools[1]
    upload_sandbox_file = tools[2]
    upload_sandbox_archive = tools[3]

    read_result = await read_attachment.ainvoke({"identifier": attachment["id"]})
    download_result = await download_attachment.ainvoke(
        {"identifier": attachment["file_name"]}
    )
    upload_file_result = await upload_sandbox_file.ainvoke({"path": "dist/app.js"})
    upload_archive_result = await upload_sandbox_archive.ainvoke({})

    assert read_result["summary"] == "report summary"
    assert download_result["bytes"] == len(b"report-body")
    assert sandbox.files["/home/user/report.txt"] == b"report-body"
    assert upload_file_result["file_name"] == "app.js"
    assert upload_archive_result["storage_key"] == "sandbox-snapshots/snapshot.tar.gz"
    assert len(upload_service.output_uploads) == 1
    assert len(upload_service.archive_uploads) == 1
