from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from test.phase4_helpers import (
    FakeEventPublisher,
    FakeSandbox,
    FakeSandboxManager,
    make_attachment,
    make_plan_step,
    make_state,
    make_step_result,
)

plan_node_module = importlib.import_module("app.agent.nodes.plan_node")
execute_node_module = importlib.import_module("app.agent.nodes.execute_node")
replan_node_module = importlib.import_module("app.agent.nodes.replan_node")
summarize_node_module = importlib.import_module("app.agent.nodes.summarize_node")


class _FakeTextLLM:
    def __init__(self, content: str) -> None:
        self._content = content
        self.messages = []

    async def ainvoke(self, messages):
        self.messages = messages
        return SimpleNamespace(content=self._content)


class _FakeLLM:
    def __init__(self, content: str) -> None:
        self._content = content

    async def ainvoke(self, _messages):
        return SimpleNamespace(content=self._content)


class _FakeReactAgent:
    def __init__(
        self, *, text: str | None = None, error: Exception | None = None
    ) -> None:
        self._text = text
        self._error = error
        self.last_payload = None

    async def ainvoke(self, _payload):
        self.last_payload = _payload
        if self._error is not None:
            raise self._error
        return {"messages": [SimpleNamespace(content=self._text)]}


@pytest.mark.asyncio
async def test_plan_node_publishes_thinking_and_plan_created(monkeypatch) -> None:
    class _FakeAttachmentParser:
        def __init__(self, _storage) -> None:
            pass

        async def enrich_contexts(self, attachments, *, multimodal_enabled: bool):
            assert multimodal_enabled is False
            return [
                {
                    **attachments[0],
                    "summary": "notes.txt 文本摘要：这是解析后的内容",
                    "content": "这是解析后的内容",
                }
            ]

    prompt_llm = _FakeTextLLM(
        """{"summary":"先初始化项目，再安装依赖并启动预览","steps":[{"title":"初始化项目","description":"创建 React/Vite 工程"},{"title":"启动预览","description":"安装依赖并返回 preview_url"}]}"""
    )
    monkeypatch.setattr(plan_node_module, "AttachmentParser", _FakeAttachmentParser)
    monkeypatch.setattr(
        plan_node_module.LLMBuilder,
        "build_structured",
        lambda _cfg, _schema: pytest.fail("plan_node should not call response_format"),
    )
    monkeypatch.setattr(
        plan_node_module.LLMBuilder,
        "build",
        lambda _cfg: prompt_llm,
    )

    publisher = FakeEventPublisher()
    state = make_state(
        attachments=[make_attachment()],
        event_publisher=publisher,
    )

    output = await plan_node_module.plan_node(state)

    assert output["message_status"] == "running"
    assert len(output["plan_steps"]) == 2
    assert publisher.events[0]["event"]["type"] == "thinking"
    assert publisher.events[1]["event"]["type"] == "plan_created"
    assert publisher.replaced_plans[0][0]["description"] == "创建 React/Vite 工程"
    assert output["attachments"][0]["content"] == "这是解析后的内容"


@pytest.mark.asyncio
async def test_plan_node_extracts_prompt_json_from_code_fence(monkeypatch) -> None:
    prompt_llm = _FakeTextLLM("""```json
{"summary":"使用提示词 JSON 完成规划","steps":[{"title":"搭建页面","description":"创建 React 页面并启动预览"}]}
```""")
    monkeypatch.setattr(
        plan_node_module.LLMBuilder,
        "build_structured",
        lambda _cfg, _schema: pytest.fail("plan_node should not call response_format"),
    )
    monkeypatch.setattr(
        plan_node_module.LLMBuilder,
        "build",
        lambda _cfg: prompt_llm,
    )

    publisher = FakeEventPublisher()
    state = make_state(event_publisher=publisher)

    output = await plan_node_module.plan_node(state)

    assert output["message_status"] == "running"
    assert output["plan_steps"][0]["description"] == "创建 React 页面并启动预览"
    assert publisher.events[-1]["event"]["summary"] == "使用提示词 JSON 完成规划"
    assert "只能返回一个合法 JSON 对象" in prompt_llm.messages[0].content


@pytest.mark.asyncio
async def test_execute_node_completes_step_and_advances(monkeypatch) -> None:
    sandbox = FakeSandbox("sandbox-success")
    monkeypatch.setattr(execute_node_module.LLMBuilder, "build", lambda _cfg: object())
    monkeypatch.setattr(
        execute_node_module, "build_tools", lambda _context: ["fake-tool"]
    )
    monkeypatch.setattr(
        execute_node_module,
        "create_react_agent",
        lambda **_kwargs: _FakeReactAgent(text="步骤执行完成，预览已启动"),
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[make_plan_step(1, "安装依赖并启动预览", title="启动预览")],
        preview_urls=["https://preview.example.com"],
        sandbox_manager=FakeSandboxManager(sandbox),
        event_publisher=publisher,
    )

    output = await execute_node_module.execute_node(state)

    assert output["current_step_index"] == 1
    assert output["plan_steps"][0]["status"] == "completed"
    assert output["sandbox_id"] == "sandbox-success"
    assert output["step_results"][0]["result_summary"] == "步骤执行完成，预览已启动"
    assert publisher.events[0]["event"]["type"] == "step_started"
    assert publisher.events[1]["event"]["type"] == "step_completed"
    assert publisher.synced_steps[-1]["step"]["status"] == "completed"


@pytest.mark.asyncio
async def test_execute_node_reuses_existing_sandbox_client(monkeypatch) -> None:
    sandbox = FakeSandbox("sandbox-reused")
    sandbox_manager = FakeSandboxManager(FakeSandbox("sandbox-unused"))
    monkeypatch.setattr(execute_node_module.LLMBuilder, "build", lambda _cfg: object())
    monkeypatch.setattr(
        execute_node_module, "build_tools", lambda _context: ["fake-tool"]
    )
    monkeypatch.setattr(
        execute_node_module,
        "create_react_agent",
        lambda **_kwargs: _FakeReactAgent(text="继续使用已有沙箱完成步骤"),
    )

    output = await execute_node_module.execute_node(
        make_state(
            plan_steps=[make_plan_step(1, "继续修改页面", title="修改页面")],
            sandbox_client=sandbox,
            sandbox_manager=sandbox_manager,
            event_publisher=FakeEventPublisher(),
        )
    )

    assert output["sandbox_client"] is sandbox
    assert output["sandbox_id"] == "sandbox-reused"
    assert sandbox_manager.calls == 0


@pytest.mark.asyncio
async def test_execute_node_marks_step_failed_when_agent_errors(monkeypatch) -> None:
    sandbox = FakeSandbox("sandbox-failed")
    monkeypatch.setattr(execute_node_module.LLMBuilder, "build", lambda _cfg: object())
    monkeypatch.setattr(
        execute_node_module, "build_tools", lambda _context: ["fake-tool"]
    )
    monkeypatch.setattr(
        execute_node_module,
        "create_react_agent",
        lambda **_kwargs: _FakeReactAgent(error=RuntimeError("npm install failed")),
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[make_plan_step(1, "安装依赖", title="安装依赖")],
        sandbox_manager=FakeSandboxManager(sandbox),
        event_publisher=publisher,
    )

    output = await execute_node_module.execute_node(state)

    assert output["current_error"] == "npm install failed"
    assert output["plan_steps"][0]["status"] == "failed"
    assert output["sandbox_id"] == "sandbox-failed"
    assert publisher.events[-1]["event"]["type"] == "step_failed"
    assert publisher.synced_steps[-1]["step"]["status"] == "failed"


@pytest.mark.asyncio
async def test_execute_node_includes_chat_history_for_memory(monkeypatch) -> None:
    sandbox = FakeSandbox("sandbox-memory")
    fake_agent = _FakeReactAgent(text="你叫小帅")
    monkeypatch.setattr(execute_node_module.LLMBuilder, "build", lambda _cfg: object())
    monkeypatch.setattr(
        execute_node_module, "build_tools", lambda _context: ["fake-tool"]
    )
    monkeypatch.setattr(
        execute_node_module,
        "create_react_agent",
        lambda **_kwargs: fake_agent,
    )

    state = make_state(
        user_input="我的名字叫什么",
        plan_steps=[make_plan_step(1, "直接回答用户问题", title="回答")],
        sandbox_manager=FakeSandboxManager(sandbox),
        messages=[
            HumanMessage(content="我的名字叫小帅"),
            AIMessage(content="好的，我记住了，你叫小帅。"),
        ],
        event_publisher=FakeEventPublisher(),
    )

    await execute_node_module.execute_node(state)

    payload = fake_agent.last_payload
    assert payload is not None
    input_messages = payload["messages"]
    assert len(input_messages) >= 3
    assert "我的名字叫小帅" in str(getattr(input_messages[0], "content", ""))
    assert "我的名字叫什么" in str(getattr(input_messages[-1], "content", ""))


@pytest.mark.asyncio
async def test_replan_node_rebuilds_remaining_steps(monkeypatch) -> None:
    prompt_llm = _FakeTextLLM(
        """{"summary":"补充重新安装依赖和重启预览步骤","steps":[{"title":"重新安装依赖","description":"再次执行 npm install"},{"title":"重新启动预览","description":"执行 npm run dev 并校验 preview_url"}]}"""
    )
    monkeypatch.setattr(
        replan_node_module.LLMBuilder,
        "build_structured",
        lambda _cfg, _schema: pytest.fail(
            "replan_node should not call response_format"
        ),
    )
    monkeypatch.setattr(
        replan_node_module.LLMBuilder,
        "build",
        lambda _cfg: prompt_llm,
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[
            make_plan_step(
                1, "创建项目", status="completed", result_summary="项目已创建"
            ),
            make_plan_step(
                2, "安装依赖", status="failed", result_summary="npm install failed"
            ),
        ],
        current_step_index=1,
        replan_count=0,
        current_error="npm install failed",
        step_results=[make_step_result(1, "项目已创建")],
        event_publisher=publisher,
    )

    output = await replan_node_module.replan_node(state)

    assert output["replan_count"] == 1
    assert output["current_step_index"] == 1
    assert len(output["plan_steps"]) == 3
    assert output["plan_steps"][1]["description"] == "再次执行 npm install"
    assert publisher.events[-1]["event"]["type"] == "plan_updated"
    assert (
        publisher.replaced_plans[-1][-1]["description"]
        == "执行 npm run dev 并校验 preview_url"
    )


@pytest.mark.asyncio
async def test_replan_node_extracts_prompt_json_with_text_prefix(monkeypatch) -> None:
    prompt_llm = _FakeTextLLM("""模型输出：
{"summary":"绕过结构化接口后继续重规划","steps":[{"title":null,"description":"重新安装依赖并再次启动预览"}]}
""")
    monkeypatch.setattr(
        replan_node_module.LLMBuilder,
        "build_structured",
        lambda _cfg, _schema: pytest.fail(
            "replan_node should not call response_format"
        ),
    )
    monkeypatch.setattr(
        replan_node_module.LLMBuilder,
        "build",
        lambda _cfg: prompt_llm,
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[
            make_plan_step(
                1, "创建项目", status="completed", result_summary="项目已创建"
            ),
            make_plan_step(
                2, "安装依赖", status="failed", result_summary="npm install failed"
            ),
        ],
        current_step_index=1,
        current_error="npm install failed",
        step_results=[make_step_result(1, "项目已创建")],
        event_publisher=publisher,
    )

    output = await replan_node_module.replan_node(state)

    assert output["replan_count"] == 1
    assert output["plan_steps"][1]["description"] == "重新安装依赖并再次启动预览"
    assert publisher.events[-1]["event"]["summary"] == "绕过结构化接口后继续重规划"
    assert "只能返回一个合法 JSON 对象" in prompt_llm.messages[0].content


@pytest.mark.asyncio
async def test_summarize_node_persists_only_final_answer_and_completes(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        summarize_node_module.LLMBuilder,
        "build",
        lambda _cfg: _FakeLLM("网站已生成。请访问 https://preview.example.com"),
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[
            make_plan_step(1, "创建项目", status="completed", result_summary="完成"),
            make_plan_step(
                2, "启动预览", status="completed", result_summary="preview 已返回"
            ),
        ],
        preview_urls=["https://preview.example.com"],
        event_publisher=publisher,
    )

    output = await summarize_node_module.summarize_node(state)

    assert output["message_status"] == "completed"
    assert output["final_answer"] == "网站已生成。请访问 https://preview.example.com"
    assert publisher.answer_chunks == []
    assert publisher.events[-1]["event"]["type"] == "completed"
    assert publisher.events[-1]["event"]["is_terminal"] is True
    assert publisher.events[-1]["event"]["terminal_reason"] == "completed"


@pytest.mark.asyncio
async def test_summarize_node_marks_retry_exhausted_failure_as_terminal(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        summarize_node_module.LLMBuilder,
        "build",
        lambda _cfg: _FakeLLM("任务失败：npm install failed"),
    )

    publisher = FakeEventPublisher()
    state = make_state(
        plan_steps=[
            make_plan_step(1, "创建项目", status="completed", result_summary="完成"),
            make_plan_step(
                2, "安装依赖", status="failed", result_summary="npm install failed"
            ),
        ],
        replan_count=3,
        current_error="npm install failed",
        agent_config={"max_retries": 3},
        event_publisher=publisher,
    )

    output = await summarize_node_module.summarize_node(state)

    assert output["message_status"] == "failed"
    assert publisher.events[-1]["event"]["type"] == "failed"
    assert publisher.events[-1]["event"]["is_terminal"] is True
    assert publisher.events[-1]["event"]["terminal_reason"] == "retry_exhausted"
