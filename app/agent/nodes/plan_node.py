from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agent.attachment_parser import AttachmentParser
from app.agent.builder import LLMBuilder
from app.agent.state import AgentState, PlanStep
from app.agent.structured_output import invoke_prompt_structured

PLAN_SYSTEM_PROMPT = """你是一个任务规划专家。
请把用户需求拆成 3 到 8 个可以独立执行的步骤。

规则：
1. 网站、网页应用、GUI、小工具、小游戏（如贪吃蛇）、计算器、数据看板、管理后台等任务默认优先规划为 Web 交付路径。
2. 如果用户明确要求 React、Next.js、Vite、Python 等技术栈，要在步骤中体现运行时准备、依赖安装、预览或运行结果验证。
3. React / Next.js / Vite 等重型前端任务，必须包含“安装依赖（可能耗时约 30 秒或更久）”步骤。
4. 如果存在附件，要显式考虑如何利用附件。
5. 如果任务需要可视化交付，规划里必须包含“生成可预览结果”相关步骤。
6. 只能输出 JSON 对象，不要 Markdown，不要额外解释。

输出格式：
{
  "summary": "一句话概括规划思路",
  "steps": [
    {
      "title": "步骤标题",
      "description": "可执行的步骤说明"
    }
  ]
}
"""


class PlanItem(BaseModel):
    title: str | None = Field(default=None)
    description: str = Field(..., min_length=1)


class PlanOutput(BaseModel):
    summary: str = Field(..., min_length=1)
    steps: list[PlanItem] = Field(..., min_length=1, max_length=8)


async def plan_node(state: AgentState) -> dict[str, Any]:
    attachments = await _prepare_attachments(state)

    await state["event_publisher"].publish(
        {"type": "thinking", "phase": "plan", "message": "开始规划任务步骤"},
        status="planning",
        source="planner",
        display_text="正在规划任务步骤",
    )

    prompt = _build_user_prompt(state["user_input"], attachments)
    result = await invoke_prompt_structured(
        state["llm_config"],
        PlanOutput,
        [
            SystemMessage(content=PLAN_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ],
        builder=LLMBuilder,
    )

    plan_steps = [
        PlanStep(
            index=index,
            title=item.title,
            description=item.description,
            status="pending",
            result_summary=None,
        )
        for index, item in enumerate(result.steps, start=1)
    ]
    await state["event_publisher"].replace_plan(plan_steps)
    await state["event_publisher"].publish(
        {
            "type": "plan_created",
            "summary": result.summary,
            "steps": plan_steps,
        },
        status="running",
        source="planner",
        display_text=result.summary,
    )

    return {
        "attachments": attachments,
        "plan_steps": plan_steps,
        "current_step_index": 0,
        "message_status": "running",
        "current_error": None,
        "messages": [HumanMessage(content=prompt)],
    }


async def _prepare_attachments(state: AgentState) -> list[Any]:
    parser = AttachmentParser(state["storage"])
    return await parser.enrich_contexts(
        state["attachments"],
        multimodal_enabled=state["multimodal_enabled"],
    )


def _build_user_prompt(user_input: str, attachments: list[dict[str, Any]]) -> str:
    if not attachments:
        return user_input

    attachment_lines = []
    for attachment in attachments:
        attachment_lines.append(
            "\n".join(
                [
                    f"- 文件名: {attachment['file_name']}",
                    f"  MIME: {attachment.get('mime_type')}",
                    f"  摘要: {attachment.get('summary') or '无'}",
                ]
            )
        )
    return f"{user_input}\n\n附件上下文：\n" + "\n".join(attachment_lines)
