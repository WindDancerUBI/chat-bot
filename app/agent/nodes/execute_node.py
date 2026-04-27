from __future__ import annotations

import asyncio
from typing import Any, cast

from langchain_core.messages import HumanMessage
from langgraph.prebuilt import create_react_agent

from app.agent.builder import LLMBuilder
from app.agent.state import AgentState, PlanStep, StepResult
from app.agent.tools import AgentToolContext, build_tools
from app.sandbox.snapshot import SandboxSessionManager

EXECUTE_SYSTEM_PROMPT = """你是一个任务执行专家。
你必须围绕当前步骤执行，不要偏离目标。

执行规则：
1. 优先调用工具，不要虚构执行结果。
2. 如果是网站或前端任务，必须准备运行时、安装依赖并启动可访问预览，而不是只生成代码文本。
3. 如果步骤失败，返回“失败类型 / 失败命令或工具 / 关键错误 / 建议修正”的摘要，供后续重新规划使用。
4. 启动预览必须优先使用 start_preview_server 工具；该工具会验证 URL 可访问，成功后不要再用 lsof/netstat/ss 重复检查端口。
5. 每次回答都要围绕“当前步骤”的完成结果进行总结。
"""


async def execute_node(state: AgentState) -> dict[str, Any]:
    if state["current_step_index"] >= len(state["plan_steps"]):
        return {}

    step = state["plan_steps"][state["current_step_index"]]
    sandbox_client = state.get("sandbox_client")
    if sandbox_client is None:
        sandbox_manager = cast(SandboxSessionManager, state["sandbox_manager"])
        sandbox_client = await sandbox_manager.get_or_create_sandbox(
            state["session_id"]
        )

    running_step = cast(
        PlanStep,
        {
            **step,
            "status": "running",
            "result_summary": step["result_summary"],
        },
    )
    updated_steps = list(state["plan_steps"])
    updated_steps[state["current_step_index"]] = running_step
    await state["event_publisher"].sync_step(running_step, started=True)
    await state["event_publisher"].publish(
        {
            "type": "step_started",
            "step_index": step["index"],
            "title": step["title"],
            "description": step["description"],
        },
        status="running",
        step_index=step["index"],
        source="executor",
        display_text=step["description"],
    )

    try:
        react_agent = create_react_agent(
            model=LLMBuilder.build(state["llm_config"]),
            tools=build_tools(
                AgentToolContext(
                    session_id=state["session_id"],
                    message_id=state["message_id"],
                    step_index=step["index"],
                    sandbox=sandbox_client,
                    sandbox_manager=state["sandbox_manager"],
                    storage=state["storage"],
                    upload_service=state["upload_service"],
                    attachments=state["attachments"],
                    preview_urls=state["preview_urls"],
                    event_publisher=state["event_publisher"],
                    sandbox_root=state["sandbox_root"],
                    db_lock=asyncio.Lock(),
                )
            ),
            prompt=EXECUTE_SYSTEM_PROMPT,
        )

        execute_prompt = _build_execute_prompt(state, step)
        history_messages = list(state.get("messages", []))
        agent_result = await react_agent.ainvoke(
            {
                "messages": [
                    *history_messages,
                    HumanMessage(content=execute_prompt),
                ]
            }
        )
        step_summary = _extract_message_text(agent_result["messages"][-1])
    except Exception as exc:
        failed_step = cast(
            PlanStep,
            {
                **step,
                "status": "failed",
                "result_summary": str(exc),
            },
        )
        updated_steps[state["current_step_index"]] = failed_step
        await state["event_publisher"].sync_step(
            failed_step, started=True, completed=True
        )
        await state["event_publisher"].publish(
            {
                "type": "step_failed",
                "step_index": step["index"],
                "title": step["title"],
                "description": step["description"],
                "error": str(exc),
            },
            status="running",
            step_index=step["index"],
            source="executor",
            display_text=str(exc),
        )
        return {
            "plan_steps": updated_steps,
            "sandbox_client": sandbox_client,
            "sandbox_id": sandbox_client.sandbox_id,
            "message_status": "running",
            "current_error": str(exc),
            "preview_urls": list(state["preview_urls"]),
        }

    completed_step = cast(
        PlanStep,
        {
            **step,
            "status": "completed",
            "result_summary": step_summary,
        },
    )
    updated_steps[state["current_step_index"]] = completed_step
    step_result = StepResult(
        step_index=step["index"],
        title=step["title"],
        description=step["description"],
        status="completed",
        result_summary=step_summary,
        data={"preview_urls": list(state["preview_urls"])},
    )
    await state["event_publisher"].sync_step(
        completed_step, started=True, completed=True
    )
    await state["event_publisher"].publish(
        {
            "type": "step_completed",
            "step_index": step["index"],
            "title": step["title"],
            "description": step["description"],
            "result_summary": step_summary,
            "preview_urls": list(state["preview_urls"]),
        },
        status="running",
        step_index=step["index"],
        source="executor",
        display_text=step_summary,
    )
    return {
        "plan_steps": updated_steps,
        "current_step_index": state["current_step_index"] + 1,
        "step_results": [step_result],
        "sandbox_client": sandbox_client,
        "sandbox_id": sandbox_client.sandbox_id,
        "message_status": "running",
        "current_error": None,
        "preview_urls": list(state["preview_urls"]),
    }


def _build_execute_prompt(state: AgentState, step: PlanStep) -> str:
    completed_summary = (
        "\n".join(
            f"步骤 {item['step_index']}: {item.get('result_summary') or '无结果摘要'}"
            for item in state["step_results"]
        )
        or "无"
    )
    preview_hint = (
        "\n需要可视化交付时，必须产生至少一个可访问 preview_url。"
        if any(
            keyword in state["user_input"].lower()
            for keyword in (
                "网页",
                "网站",
                "react",
                "next",
                "vite",
                "dashboard",
                "管理后台",
            )
        )
        else ""
    )
    history_context = _build_history_context(state.get("messages", []))
    history_block = f"\n最近对话上下文：\n{history_context}" if history_context else ""
    return (
        f"用户原始需求：{state['user_input']}\n"
        f"已完成步骤摘要：{completed_summary}\n"
        f"当前步骤：第 {step['index']} 步，{step['description']}\n"
        f"当前附件数：{len(state['attachments'])}{preview_hint}{history_block}"
    )


def _build_history_context(messages: list[Any], limit: int = 8) -> str:
    rows: list[str] = []
    for message in messages[-limit:]:
        role = _extract_role(message)
        text = _extract_message_text(message).strip()
        if not text:
            continue
        rows.append(f"{role}: {text}")
    return "\n".join(rows)


def _extract_role(message: Any) -> str:
    role = str(getattr(message, "type", "")).lower()
    if role in {"human", "user"}:
        return "用户"
    if role in {"ai", "assistant"}:
        return "助手"
    return "系统"


def _extract_message_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(part for part in parts if part)
    return str(content)
