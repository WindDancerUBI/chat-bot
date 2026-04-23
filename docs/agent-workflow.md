# Agent 工作流设计文档

## 1. 概述

整个 Agent 工作流基于 **LangGraph** 状态机实现，采用 **Plan-and-Execute** 范式与 **ReAct** 执行范式结合的架构。

核心流程：
1. **Plan Agent** 接收用户输入，生成结构化计划步骤
2. **ReAct Agent** 按步骤逐一执行，每步可调用工具
3. 执行中若遇到问题，触发 **Re-Plan**，更新剩余步骤
4. 全部步骤完成后，**Summarizer** 汇总生成最终答案

---

## 2. LangGraph 状态定义

```python
# app/agent/state.py
from typing import TypedDict, Annotated, Literal
from langgraph.graph.message import add_messages
import operator

class PlanStep(TypedDict):
    index: int                   # 步骤序号（从1开始）
    description: str             # 步骤描述
    status: Literal["pending", "running", "completed", "failed"]
    result: str | None           # 执行结果摘要

class AgentState(TypedDict):
    # 输入
    user_input: str              # 用户原始输入
    conversation_id: str         # 会话ID
    message_id: str              # 当前消息ID
    attachments: list[dict]      # 附件列表 [{name, url, mime_type}]

    # 规划
    plan_steps: list[PlanStep]   # 当前计划步骤列表
    current_step_index: int      # 当前执行到第几步（0-based）
    replan_count: int            # 重新规划次数（防止无限循环）

    # 执行历史（用于上下文拼接）
    messages: Annotated[list, add_messages]   # LangChain messages 列表
    step_results: Annotated[list[str], operator.add]  # 每步结果累积

    # 沙箱
    sandbox_id: str | None       # 当前 E2B sandbox ID

    # 输出
    preview_urls: list[str]      # 本轮执行产生的所有预览 URL（累积）
    final_answer: str | None     # 最终答案

    # 流式推送回调
    event_queue: object          # asyncio.Queue
                                 # 每个事件推入后由 ChatService 双通道处理：
                                 # 1) yield 给 StreamingResponse（SSE 推送）
                                 # 2) INSERT INTO message_events + LPUSH Redis（持久化）
```

---

## 3. 工作流节点设计

### 3.1 工作流图

```
                    ┌─────────────┐
                    │  __start__  │
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │  plan_node  │  ← Plan Agent 生成步骤
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
               ┌────│ route_step  │────┐
               │    └─────────────┘    │
               │ 有步骤未执行            │ 全部完成
               │                       │
        ┌──────▼──────┐        ┌───────▼──────┐
        │ execute_node│        │ summarize_node│
        │(ReAct Agent)│        └───────┬───────┘
        └──────┬──────┘                │
               │                ┌──────▼──────┐
          ┌────▼─────┐          │   __end__   │
          │route_after│          └─────────────┘
          │_execute   │
          └────┬──────┘
               │
       ┌───────┼────────┐
       │       │        │
  继续下步   replan   完成
       │       │        │
       └───→route_step  └→summarize_node
               ↑
          replan_node（更新步骤列表）
```

### 3.2 各节点详细设计

#### Plan Node（规划节点）

**职责**：接收用户输入，调用 LLM 生成结构化计划步骤列表。

```python
# app/agent/nodes/plan_node.py

PLAN_SYSTEM_PROMPT = """你是一个任务规划专家。
根据用户的需求，将任务分解为清晰、可执行的步骤。
每个步骤应该明确、具体，且可以独立执行。
步骤数量控制在 3-8 个之间，避免过于细碎或过于宏观。

输出格式（严格 JSON）：
{
  "steps": [
    {"index": 1, "description": "步骤描述"},
    {"index": 2, "description": "步骤描述"},
    ...
  ],
  "summary": "整体任务目标的一句话总结"
}

如果存在上传的附件，请考虑如何利用它们。
如果是代码相关任务，规划时需要考虑在沙箱中执行代码和预览结果。
"""

async def plan_node(state: AgentState, config: RunnableConfig) -> dict:
    """
    Plan Agent 节点：
    1. 构建规划 Prompt（包含用户输入和附件信息）
    2. 调用 LLM 生成结构化计划
    3. 解析计划步骤，更新 state
    4. 发送 plan_created 事件到 event_queue
    """
    llm = _get_llm(config)  # 从 config 中获取用户配置的 LLM

    # 构建 prompt，注入附件信息
    user_content = state["user_input"]
    if state.get("attachments"):
        att_desc = "\n".join(
            f"- {a['name']} ({a['mime_type']}): {a['url']}"
            for a in state["attachments"]
        )
        user_content += f"\n\n用户上传的附件：\n{att_desc}"

    messages = [
        SystemMessage(content=PLAN_SYSTEM_PROMPT),
        HumanMessage(content=user_content),
    ]

    response = await llm.ainvoke(messages)
    plan_data = json.loads(extract_json(response.content))

    steps = [
        PlanStep(
            index=s["index"],
            description=s["description"],
            status="pending",
            result=None,
        )
        for s in plan_data["steps"]
    ]

    # 推送 plan_created 事件
    await state["event_queue"].put({
        "type": "plan_created",
        "steps": steps,
        "summary": plan_data.get("summary", ""),
    })

    return {
        "plan_steps": steps,
        "current_step_index": 0,
        "messages": messages + [response],
    }
```

#### Execute Node（ReAct 执行节点）

**职责**：取当前步骤，用 ReAct 模式调用工具执行，将结果写回 state。

> **事件双通道写入**：节点内所有 `event_queue.put()` 调用由 ChatService 统一拦截处理：
> - SSE `yield`：实时推送给前端
> - `persist_event()`：异步写入 `message_events` 表 + Redis List（不阻塞当前节点执行）

```python
# app/agent/nodes/execute_node.py

EXECUTE_SYSTEM_PROMPT = """你是一个任务执行专家，使用 ReAct 范式执行任务步骤。
你可以使用提供的工具来完成当前步骤。

当前总体任务：{overall_task}
已完成的步骤摘要：{completed_summary}
当前需要执行的步骤：第 {step_index} 步 - {step_description}

执行原则：
1. 优先使用工具完成任务，不要猜测结果
2. 代码执行必须在沙箱中进行
3. 如果需要创建文件或运行代码，使用沙箱工具
4. 如果该步骤需要多个工具配合，按顺序使用
5. 执行完成后，简洁总结本步骤的结果
"""

async def execute_node(state: AgentState, config: RunnableConfig) -> dict:
    """
    ReAct Agent 执行节点：
    1. 取当前步骤
    2. 构建带工具的 ReAct Agent
    3. 执行步骤（过程中推送 tool_called / tool_result 事件）
    4. 记录步骤结果
    5. 推送 step_completed 事件
    """
    step = state["plan_steps"][state["current_step_index"]]
    llm = _get_llm(config)
    tools = _get_tools(state, config)  # 包含沙箱工具、搜索工具等

    # 更新步骤状态为 running
    await state["event_queue"].put({
        "type": "step_started",
        "step_index": step["index"],
        "description": step["description"],
    })

    # 构建 ReAct Agent（使用 LangGraph create_react_agent）
    agent = create_react_agent(
        model=llm,
        tools=tools,
        # 注入工具调用事件回调
    )

    completed_summary = "\n".join(
        f"步骤{r['index']}: {r['result']}"
        for r in state["step_results"]
        if r.get("result")
    )

    result = await agent.ainvoke({
        "messages": [
            SystemMessage(content=EXECUTE_SYSTEM_PROMPT.format(
                overall_task=state["user_input"],
                completed_summary=completed_summary or "（无）",
                step_index=step["index"],
                step_description=step["description"],
            ))
        ]
    }, config=config)

    step_result = result["messages"][-1].content

    # 标记步骤完成，推送事件
    updated_steps = list(state["plan_steps"])
    updated_steps[state["current_step_index"]] = {
        **step,
        "status": "completed",
        "result": step_result,
    }

    await state["event_queue"].put({
        "type": "step_completed",
        "step_index": step["index"],
        "result": step_result,
    })

    return {
        "plan_steps": updated_steps,
        "current_step_index": state["current_step_index"] + 1,
        "step_results": [{"index": step["index"], "result": step_result}],
    }
```

#### Re-Plan Node（重新规划节点）

**职责**：执行某步骤失败或需要调整时，基于已完成结果更新剩余步骤。

```python
REPLAN_SYSTEM_PROMPT = """你是一个任务规划专家。
当前任务执行遇到了问题，需要根据已完成的步骤结果，重新规划剩余步骤。

原始任务：{original_task}
已完成步骤：
{completed_steps}

遇到的问题：{problem}

请输出更新后的剩余步骤（JSON 格式，步骤序号从上次继续）：
{
  "steps": [
    {"index": N, "description": "步骤描述"},
    ...
  ]
}
"""

async def replan_node(state: AgentState, config: RunnableConfig) -> dict:
    """
    重新规划节点：
    1. 分析已完成结果和当前问题
    2. 生成更新后的剩余步骤
    3. 推送 plan_updated 事件
    """
    # ... 调用 LLM 重新规划
    await state["event_queue"].put({
        "type": "plan_updated",
        "steps": new_steps,
        "reason": "根据执行情况调整计划",
    })
    return {
        "plan_steps": completed_steps + new_steps,
        "replan_count": state["replan_count"] + 1,
    }
```

#### Summarize Node（总结节点）

**职责**：汇总所有步骤结果，生成最终答案（流式输出）。

```python
SUMMARIZE_SYSTEM_PROMPT = """你是一个任务总结专家。
根据已执行的所有步骤结果，生成清晰、完整的最终答案。

原始任务：{original_task}
执行步骤与结果：
{steps_summary}

请生成：
1. 任务完成情况的总结
2. 关键成果的说明
3. 如果有创建文件或代码，说明在哪里可以找到/预览
"""

async def summarize_node(state: AgentState, config: RunnableConfig) -> dict:
    """
    总结节点：流式生成最终答案，逐 token 推送 answer_chunk 事件
    """
    llm = _get_llm(config)

    full_answer = ""
    async for chunk in llm.astream(messages):
        full_answer += chunk.content
        await state["event_queue"].put({
            "type": "answer_chunk",
            "content": chunk.content,
        })

    await state["event_queue"].put({
        "type": "completed",
        "final_answer": full_answer,
    })

    return {"final_answer": full_answer}
```

---

## 4. 路由条件函数

```python
# app/agent/workflow.py

def route_step(state: AgentState) -> str:
    """判断是否还有步骤需要执行"""
    if state["current_step_index"] >= len(state["plan_steps"]):
        return "summarize"
    return "execute"

def route_after_execute(state: AgentState) -> str:
    """执行后判断：继续/重新规划/完成"""
    current_step = state["plan_steps"][state["current_step_index"] - 1]
    if current_step["status"] == "failed":
        if state["replan_count"] < 3:  # 最多重新规划3次
            return "replan"
        return "summarize"  # 超出重新规划次数，直接总结
    if state["current_step_index"] >= len(state["plan_steps"]):
        return "summarize"
    return "continue"
```

---

## 5. LangGraph 工作流组装

```python
# app/agent/workflow.py

from langgraph.graph import StateGraph, END

def build_workflow() -> CompiledStateGraph:
    builder = StateGraph(AgentState)

    # 注册节点
    builder.add_node("plan", plan_node)
    builder.add_node("execute", execute_node)
    builder.add_node("replan", replan_node)
    builder.add_node("summarize", summarize_node)

    # 入口
    builder.set_entry_point("plan")

    # 边
    builder.add_conditional_edges("plan", route_step, {
        "execute": "execute",
        "summarize": "summarize",
    })
    builder.add_conditional_edges("execute", route_after_execute, {
        "continue": "execute",       # 注意：通过 route_step 循环
        "replan": "replan",
        "summarize": "summarize",
    })
    builder.add_edge("replan", "execute")  # 重新规划后继续执行
    builder.add_edge("summarize", END)

    return builder.compile()
```

---

## 6. LLM 构建器

```python
# app/agent/builder.py

from langchain_openai import ChatOpenAI
from app.model import ConfigModel

class LLMBuilder:
    """根据用户 llm_config 构建 LangChain LLM 实例"""

    @staticmethod
    def build(llm_config: dict) -> ChatOpenAI:
        """
        支持任何兼容 OpenAI 协议的模型：
        - OpenAI (gpt-4o, gpt-4o-mini)
        - DeepSeek (deepseek-chat, deepseek-reasoner)
        - Qwen (qwen-max, qwen-plus)
        - Claude via OpenAI-compatible proxy
        - 本地 Ollama / vLLM
        """
        return ChatOpenAI(
            base_url=llm_config["base_url"],
            api_key=llm_config["api_key"],
            model=llm_config["model_name"],
            temperature=llm_config["temperature"],
            max_tokens=llm_config["max_tokens"],
            streaming=True,  # 开启流式以支持逐 token 推送
        )
```

---

## 7. 工具列表

| 工具名 | 类型 | 说明 |
|--------|------|------|
| `run_python` | 沙箱 | 在 E2B 中执行 Python 代码，返回 stdout/stderr |
| `run_nodejs` | 沙箱 | 在 E2B 中执行 Node.js 代码 |
| `run_shell` | 沙箱 | 在 E2B 中执行 Shell 命令 |
| `write_file` | 沙箱 | 在 E2B 沙箱写入文件内容 |
| `read_file` | 沙箱 | 读取 E2B 沙箱中的文件 |
| `list_files` | 沙箱 | 列出 E2B 沙箱目录内容 |
| `start_web_server` | 沙箱 | 在沙箱中启动 HTTP 服务，返回预览 URL |
| `browse_web` | 沙箱 | 使用 Playwright 在沙箱中访问网页 |
| `search_web` | 外部 | 通过 Tavily API 进行网页搜索 |
| `read_attachment` | 内部 | 读取用户上传的附件内容（从 COS/OSS 获取） |

---

## 8. 重新规划触发条件

满足以下任一条件时，`route_after_execute` 返回 `"replan"`：
1. 当前步骤执行抛出异常（工具调用失败、LLM 调用失败）
2. 当前步骤执行结果被 LLM 评估为"步骤失败"
3. ReAct Agent 达到最大迭代次数仍未完成

**限制**：`replan_count < 3`，超过后强制进入总结节点，避免无限循环。

---

## 9. 跨消息上下文延续

当用户发送后续消息（在同一会话中继续调整）时：

1. 从数据库加载该会话的历史消息（`role=user|assistant`）
2. 加载沙箱快照（从 COS/OSS 下载并恢复到新 E2B 实例）
3. 将历史 `messages` 注入 AgentState，LLM 可感知之前的工作成果
4. Plan Agent 在规划时考虑"之前已完成的工作"，只规划增量步骤

```python
# 历史消息注入示例
history_messages = await load_conversation_history(conversation_id, db)
initial_state = AgentState(
    user_input=new_user_input,
    messages=history_messages,  # 注入历史
    sandbox_id=await restore_sandbox(conversation_id),  # 恢复沙箱
    ...
)
```
