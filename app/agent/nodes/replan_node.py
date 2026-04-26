from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agent.builder import LLMBuilder
from app.agent.state import AgentState, PlanStep
from app.agent.structured_output import invoke_prompt_structured

REPLAN_SYSTEM_PROMPT = """你是一个任务重规划专家。
请基于失败步骤、最近错误和已完成结果，重新规划剩余步骤。

规则：
1. 已完成的步骤不要重做。
2. 如果是网站或前端任务，优先围绕依赖安装失败、构建失败、预览启动失败进行修正。
3. 输出只包含剩余步骤，不要重复已完成步骤。
4. 针对 npm/pnpm install 失败、构建命令失败、端口未监听、Node/Python 版本错误、依赖缺失等问题，必须给出可执行的修正步骤。
5. 如果需要重新启动预览，步骤中要明确“启动服务并验证 preview_url 可访问”。
6. 只能输出 JSON 对象，不要 Markdown，不要额外解释。

输出格式：
{
  "summary": "一句话概括重规划思路",
  "steps": [
    {
      "title": "步骤标题",
      "description": "后续剩余步骤说明"
    }
  ]
}
"""


class ReplanItem(BaseModel):
    title: str | None = Field(default=None)
    description: str = Field(..., min_length=1)


class ReplanOutput(BaseModel):
    summary: str = Field(..., min_length=1)
    steps: list[ReplanItem] = Field(default_factory=list, max_length=8)


async def replan_node(state: AgentState) -> dict[str, Any]:
    failed_step = state["plan_steps"][state["current_step_index"]]
    completed_steps = [step for step in state["plan_steps"] if step["status"] == "completed"]

    result = await invoke_prompt_structured(
        state["llm_config"],
        ReplanOutput,
        [
            SystemMessage(content=REPLAN_SYSTEM_PROMPT),
            HumanMessage(content=_build_replan_prompt(state, failed_step)),
        ],
        builder=LLMBuilder,
    )

    rebuilt_steps = list(completed_steps)
    next_index = len(completed_steps) + 1
    for item in result.steps:
        rebuilt_steps.append(
            PlanStep(
                index=next_index,
                title=item.title,
                description=item.description,
                status="pending",
                result_summary=None,
            )
        )
        next_index += 1

    await state["event_publisher"].replace_plan(rebuilt_steps)
    await state["event_publisher"].publish(
        {
            "type": "plan_updated",
            "summary": result.summary,
            "steps": rebuilt_steps,
            "replan_count": state["replan_count"] + 1,
        },
        status="planning",
        step_index=failed_step["index"],
        source="planner",
        display_text=result.summary,
    )

    return {
        "plan_steps": rebuilt_steps,
        "current_step_index": len(completed_steps),
        "replan_count": state["replan_count"] + 1,
        "message_status": "planning",
        "current_error": None,
    }


def _build_replan_prompt(state: AgentState, failed_step: PlanStep) -> str:
    completed_summary = "\n".join(
        f"步骤 {result['step_index']}: {result.get('result_summary') or '无结果'}"
        for result in state["step_results"]
    ) or "无"
    return (
        f"原始需求：{state['user_input']}\n"
        f"失败步骤：第 {failed_step['index']} 步，{failed_step['description']}\n"
        f"错误摘要：{state.get('current_error') or failed_step.get('result_summary') or '未知错误'}\n"
        f"已完成步骤：{completed_summary}\n"
        "请只输出后续剩余步骤。"
    )
