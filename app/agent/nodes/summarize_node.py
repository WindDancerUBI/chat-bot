from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent.builder import LLMBuilder
from app.agent.state import AgentState, MessageStatus

SUMMARIZE_SYSTEM_PROMPT = """你是一个任务总结助手。
请基于已完成步骤、错误信息和预览链接给出最终回答。

要求：
1. 如果有 preview_urls，必须明确告诉用户如何访问。
2. 如果任务失败，要说明失败原因和当前已完成内容。
3. 回答要简洁，但必须包含交付结果、关键文件或预览说明。
"""


async def summarize_node(state: AgentState) -> dict[str, Any]:
    llm = LLMBuilder.build(state["llm_config"])
    prompt = _build_summary_prompt(state)
    response = await llm.ainvoke(
        [
            SystemMessage(content=SUMMARIZE_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
    )

    final_answer = _extract_response_text(response).strip()
    final_status = _resolve_final_status(state)
    event_type = "completed" if final_status == "completed" else "failed"
    terminal_reason = _resolve_terminal_reason(state, final_status)
    await state["event_publisher"].publish(
        {
            "type": event_type,
            "final_answer": final_answer,
            "preview_urls": state["preview_urls"],
            "error": state.get("current_error"),
            "is_terminal": True,
            "terminal_reason": terminal_reason,
        },
        status=final_status,
        source="assistant",
        display_text=final_answer[:200] if final_answer else None,
    )

    return {
        "final_answer": final_answer,
        "message_status": final_status,
        "current_error": state.get("current_error"),
    }


def _build_summary_prompt(state: AgentState) -> str:
    step_lines = []
    for step in state["plan_steps"]:
        step_lines.append(
            f"步骤 {step['index']} [{step['status']}]: {step['description']} / {step.get('result_summary') or '无结果摘要'}"
        )
    preview_lines = state["preview_urls"] or ["无"]
    return (
        f"用户需求：{state['user_input']}\n"
        f"步骤执行情况：\n" + "\n".join(step_lines) + "\n"
        f"预览地址：{preview_lines}\n"
        f"当前错误：{state.get('current_error') or '无'}"
    )


def _extract_response_text(response: Any) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in content
        )
    return str(content)


def _resolve_final_status(state: AgentState) -> MessageStatus:
    has_failed_step = any(step["status"] == "failed" for step in state["plan_steps"])
    if state.get("current_error") and has_failed_step:
        return "failed"
    return "completed"


def _resolve_terminal_reason(state: AgentState, final_status: MessageStatus) -> str:
    if final_status == "completed":
        return "completed"

    max_retries = int(state["agent_config"].get("max_retries", 3))
    replan_count = int(state.get("replan_count", 0))
    if replan_count >= max_retries and state.get("current_error"):
        return "retry_exhausted"
    return "failed"
