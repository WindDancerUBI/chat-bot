# SSE 事件规范文档

## 1. 概述

后端通过 **Server-Sent Events（SSE）** 将 Agent 工作流的每个阶段实时推送给前端。
前端使用 `EventSource` 或 `fetch` + `ReadableStream` 订阅事件流，渲染 Chat Running 页面。

---

## 2. 连接方式

### 2.1 触发消息并建立事件流

```http
POST /api/chat/{conversation_id}/messages
Content-Type: application/json
Authorization: Bearer <jwt_token>

{
  "message": "用户输入的内容",
  "attachment_ids": ["uuid1", "uuid2"]  // 可选，已上传附件的ID列表
}

响应：
Content-Type: text/event-stream
Cache-Control: no-cache
X-Accel-Buffering: no

data: {"type": "connected", ...}\n\n
data: {"type": "plan_created", ...}\n\n
...
data: {"type": "completed", ...}\n\n
```

### 2.2 SSE 数据格式

每条 SSE 消息统一格式（JSON）：

```js
data: {JSON 对象}\n\n
```

---

## 3. 事件类型完整定义

### 3.1 `connected` — 连接建立

工作流开始执行时，立即发送。

```json
{
  "type": "connected",
  "message_id": "uuid-string",
  "conversation_id": "uuid-string",
  "timestamp": "2026-04-23T10:00:00Z"
}
```

---

### 3.2 `thinking` — LLM 思考中

在 Plan Node 或 Execute Node 开始调用 LLM 前发送，告知用户正在思考。

```json
{
  "type": "thinking",
  "message": "正在分析任务并制定计划...",
  "timestamp": "2026-04-23T10:00:01Z"
}
```

---

### 3.3 `plan_created` — 计划步骤生成

Plan Agent 生成计划步骤后发送。

```json
{
  "type": "plan_created",
  "summary": "创建一个展示数据可视化的网页应用",
  "steps": [
    { "index": 1, "description": "搜索相关数据可视化库的使用方法", "status": "pending" },
    { "index": 2, "description": "创建 HTML/CSS/JS 基础结构", "status": "pending" },
    { "index": 3, "description": "编写数据处理代码并生成图表", "status": "pending" },
    { "index": 4, "description": "在沙箱中运行并预览效果", "status": "pending" },
    { "index": 5, "description": "优化样式和交互体验", "status": "pending" }
  ],
  "total_steps": 5,
  "timestamp": "2026-04-23T10:00:02Z"
}
```

---

### 3.4 `plan_updated` — 计划步骤更新（重新规划）

执行过程中需要调整计划时发送。

```json
{
  "type": "plan_updated",
  "reason": "数据格式与预期不符，需要调整处理方式",
  "steps": [
    { "index": 1, "description": "搜索相关数据可视化库的使用方法", "status": "completed" },
    { "index": 2, "description": "创建 HTML/CSS/JS 基础结构", "status": "completed" },
    { "index": 3, "description": "调整数据解析逻辑以适配新格式", "status": "pending" },
    { "index": 4, "description": "重新生成图表并预览", "status": "pending" }
  ],
  "total_steps": 4,
  "replan_count": 1,
  "timestamp": "2026-04-23T10:01:30Z"
}
```

---

### 3.5 `step_started` — 步骤开始执行

每个步骤开始前发送。

```json
{
  "type": "step_started",
  "step_index": 2,
  "description": "创建 HTML/CSS/JS 基础结构",
  "total_steps": 5,
  "timestamp": "2026-04-23T10:00:10Z"
}
```

---

### 3.6 `step_completed` — 步骤执行完成

每个步骤完成后发送。

```json
{
  "type": "step_completed",
  "step_index": 2,
  "description": "创建 HTML/CSS/JS 基础结构",
  "result": "已创建 index.html、style.css 和 main.js 三个文件，包含基本页面结构",
  "total_steps": 5,
  "timestamp": "2026-04-23T10:00:45Z"
}
```

---

### 3.7 `step_failed` — 步骤执行失败

步骤执行出错时发送（之后可能触发 `plan_updated`）。

```json
{
  "type": "step_failed",
  "step_index": 3,
  "description": "编写数据处理代码并生成图表",
  "error": "模块 'pandas' 未安装",
  "timestamp": "2026-04-23T10:01:20Z"
}
```

---

### 3.8 `tool_called` — 工具调用

ReAct Agent 调用工具时发送（展示在步骤详情中）。

```json
{
  "type": "tool_called",
  "tool_name": "run_python",
  "tool_display_name": "执行 Python 代码",
  "tool_icon": "code",
  "input_preview": "import pandas as pd\ndf = pd.read_csv('/home/user/data.csv')\nprint(df.head())",
  "step_index": 3,
  "call_id": "call-uuid-001",
  "timestamp": "2026-04-23T10:00:50Z"
}
```

**tool_display_name 与 tool_icon 映射**：

| tool_name                | tool_display_name | tool_icon     |
| ------------------------ | ----------------- | ------------- |
| `run_python`           | 执行 Python 代码  | `code`      |
| `run_nodejs`           | 执行 Node.js 代码 | `code`      |
| `run_shell`            | 执行 Shell 命令   | `terminal`  |
| `write_file`           | 写入文件          | `file-edit` |
| `read_sandbox_file`    | 读取文件          | `file`      |
| `list_sandbox_files`   | 查看文件列表      | `folder`    |
| `start_preview_server` | 启动预览服务      | `globe`     |
| `search_web`           | 搜索网络          | `search`    |
| `read_attachment`      | 读取附件          | `paperclip` |

---

### 3.9 `tool_result` — 工具调用结果

工具执行完毕后发送。

```json
{
  "type": "tool_result",
  "tool_name": "run_python",
  "call_id": "call-uuid-001",
  "output_preview": "   name  age  score\n0  Alice   25     90\n1   Bob   30     85",
  "success": true,
  "step_index": 3,
  "timestamp": "2026-04-23T10:00:52Z"
}
```

---

### 3.10 `preview_url` — 沙箱预览 URL

启动预览服务后发送，前端可嵌入 iframe 展示。

```json
{
  "type": "preview_url",
  "url": "https://3000-abc123.e2b.dev",
  "port": 3000,
  "description": "网页应用预览",
  "step_index": 4,
  "timestamp": "2026-04-23T10:01:10Z"
}
```

---

### 3.11 `file_created` — 沙箱文件创建通知

沙箱中创建了重要文件时发送（可选，用于实时展示产物）。

```json
{
  "type": "file_created",
  "file_name": "index.html",
  "file_path": "/home/user/app/index.html",
  "file_size": 2048,
  "step_index": 2,
  "timestamp": "2026-04-23T10:00:40Z"
}
```

---

### 3.12 `answer_chunk` — 最终答案流式 token

Summarizer 节点流式生成最终答案时，逐 token 发送。

```json
{
  "type": "answer_chunk",
  "content": "已成功创建",
  "timestamp": "2026-04-23T10:02:00Z"
}
```

前端收到连续 `answer_chunk` 后，将 `content` 拼接渲染为最终 Markdown 回复。

---

### 3.13 `attachments_uploaded` — 沙箱产物上传完成

工作流结束后，沙箱文件打包上传到 COS/OSS 完成时发送。

```json
{
  "type": "attachments_uploaded",
  "files": [
    {
      "file_name": "app.zip",
      "url": "https://cos.ap-shanghai.myqcloud.com/chat-bot-files/sandbox-outputs/conv-id/msg-id/app.zip",
      "size": 15360,
      "description": "本次生成的完整项目文件"
    }
  ],
  "timestamp": "2026-04-23T10:02:15Z"
}
```

---

### 3.14 `completed` — 工作流完成

整个工作流执行完毕时发送（最后一条事件）。

```json
{
  "type": "completed",
  "message_id": "uuid-string",
  "final_answer": "完整的最终回复内容（也可由前端拼接 answer_chunk 得到）",
  "duration_ms": 45230,
  "total_steps": 5,
  "completed_steps": 5,
  "timestamp": "2026-04-23T10:02:20Z"
}
```

---

### 3.15 `error` — 全局错误

整个工作流发生不可恢复的错误时发送。

```json
{
  "type": "error",
  "code": "LLM_UNAVAILABLE",
  "message": "LLM 服务暂时不可用，请检查 API Key 配置",
  "timestamp": "2026-04-23T10:00:05Z"
}
```

**错误码列表**：

| code                      | 说明                                       |
| ------------------------- | ------------------------------------------ |
| `LLM_UNAVAILABLE`       | LLM 服务不可用（API Key 错误、网络超时等） |
| `LLM_NOT_CONFIGURED`    | 用户未配置 LLM                             |
| `SANDBOX_CREATE_FAILED` | E2B 沙箱创建失败                           |
| `SANDBOX_TIMEOUT`       | 沙箱执行超时                               |
| `MAX_REPLAN_EXCEEDED`   | 超过最大重新规划次数                       |
| `INTERNAL_ERROR`        | 服务内部错误                               |

---

## 4. 完整事件流时序示例

```
SSE 连接建立
  └── data: {"type": "connected", "message_id": "...", ...}

Plan Agent 阶段
  └── data: {"type": "thinking", "message": "正在分析任务..."}
  └── data: {"type": "plan_created", "steps": [...], "total_steps": 5}

执行步骤 1
  └── data: {"type": "step_started", "step_index": 1, ...}
  └── data: {"type": "tool_called", "tool_name": "search_web", ...}
  └── data: {"type": "tool_result", "tool_name": "search_web", ...}
  └── data: {"type": "step_completed", "step_index": 1, ...}

执行步骤 2
  └── data: {"type": "step_started", "step_index": 2, ...}
  └── data: {"type": "tool_called", "tool_name": "write_file", ...}
  └── data: {"type": "file_created", "file_name": "index.html", ...}
  └── data: {"type": "tool_result", "tool_name": "write_file", ...}
  └── data: {"type": "tool_called", "tool_name": "write_file", ...}
  └── data: {"type": "file_created", "file_name": "style.css", ...}
  └── data: {"type": "tool_result", "tool_name": "write_file", ...}
  └── data: {"type": "step_completed", "step_index": 2, ...}

... （步骤 3、4 类似）

执行步骤 4（预览）
  └── data: {"type": "step_started", "step_index": 4, ...}
  └── data: {"type": "tool_called", "tool_name": "start_preview_server", ...}
  └── data: {"type": "preview_url", "url": "https://3000-abc.e2b.dev", ...}
  └── data: {"type": "tool_result", "tool_name": "start_preview_server", ...}
  └── data: {"type": "step_completed", "step_index": 4, ...}

总结阶段
  └── data: {"type": "answer_chunk", "content": "我已成功"}
  └── data: {"type": "answer_chunk", "content": "创建了一个"}
  └── data: {"type": "answer_chunk", "content": "数据可视化网页..."}
  ... (更多 chunk)

后处理
  └── data: {"type": "attachments_uploaded", "files": [...]}
  └── data: {"type": "completed", "total_steps": 5, ...}
```

---

## 5. 事件持久化与历史回放（方案 B）

### 5.1 设计思路

SSE 事件流是一次性的：连接断开后事件消失，历史消息无法重现完整执行过程。  
为此在 `message_events` 表中同步持久化每条事件，支持：

- 前端断线重连后从 Redis 缓存快速补齐未收到的事件
- 查看历史消息时通过 REST 接口完整回放执行过程

### 5.2 双通道写入流程

```
Agent 工作流产生事件
         │
         ▼
   asyncio.Queue
    ├─────────────────────────────────────────────────────────┐
    ▼                                                         ▼
SSE 推送（yield 给 StreamingResponse）          DB 写入 + Redis 缓存
                                                  ├── INSERT INTO message_events
                                                  │     (message_id, event_type,
                                                  │      event_data, sequence)
                                                  └── LPUSH message:{id}:events <json>
                                                        (LTRIM 保留最近 200 条)
```

**sequence** 字段从 1 开始单调递增，由 ChatService 内部计数器维护，确保顺序正确。  
写入 DB 采用 `asyncio.create_task` 异步不阻塞 SSE 推送。

### 5.3 历史事件回放接口

```http
GET /api/conversations/{conversation_id}/messages/{message_id}/events
Authorization: Bearer <jwt_token>

响应 200：
{
  "message_id": "uuid-string",
  "events": [
    { "sequence": 1, "event_type": "connected", "event_data": {...}, "created_at": "..." },
    { "sequence": 2, "event_type": "thinking",  "event_data": {...}, "created_at": "..." },
    ...
  ]
}
```

前端在渲染历史消息详情时，直接调用该接口获取完整事件序列，按 `sequence` 升序回放，即可还原执行过程的每一步。

### 5.4 断线重连机制

前端断线重连时的优先级顺序：

1. **Redis 缓存**（`message:{id}:events` List）：最近 200 条，响应最快
2. **DB 查询**（`message_events` 表）：完整历史，Redis Miss 时降级使用
3. **`completed`/`error` 事件已存在**：直接渲染已完成状态，无需重建流

---

## 6. 前端实现参考

```typescript
// 订阅 SSE 事件流
async function startChat(conversationId: string, message: string) {
  const response = await fetch(`/api/chat/${conversationId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
    },
    body: JSON.stringify({ message }),
  });

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    const text = decoder.decode(value);
    const lines = text.split('\n\n').filter(Boolean);

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        const event = JSON.parse(line.slice(6));
        handleEvent(event);
      }
    }
  }
}

function handleEvent(event: SSEEvent) {
  switch (event.type) {
    case 'plan_created':
    case 'plan_updated':
      updatePlanSteps(event.steps);
      break;
    case 'step_started':
      markStepRunning(event.step_index);
      break;
    case 'step_completed':
      markStepCompleted(event.step_index, event.result);
      break;
    case 'tool_called':
      appendToolCall(event);
      break;
    case 'tool_result':
      updateToolResult(event.call_id, event.output_preview);
      break;
    case 'preview_url':
      showPreviewIframe(event.url);
      break;
    case 'answer_chunk':
      appendAnswerChunk(event.content);
      break;
    case 'completed':
      finalizeMessage(event);
      break;
    case 'error':
      showError(event.message);
      break;
  }
}
```

---

## 7. FastAPI SSE 实现骨架

```python
# app/router/chat_router.py

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from app.service.chat_service import ChatService
import asyncio
import json

router = APIRouter(prefix="/api/chat", tags=["chat"])

@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    payload: ChatRequestSchema,
    current_user: UserModel = Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
):
    async def event_generator():
        queue = asyncio.Queue()

        # 在后台启动 Agent 工作流
        asyncio.create_task(
            chat_service.run_workflow(
                conversation_id=conversation_id,
                user_id=current_user.id,
                user_input=payload.message,
                attachment_ids=payload.attachment_ids or [],
                event_queue=queue,
            )
        )

        # 从 queue 中取事件，双通道：SSE 推送 + DB/Redis 异步持久化
        sequence = 0
        while True:
            event = await queue.get()
            sequence += 1
            # 异步写入 DB 和 Redis，不阻塞 SSE 推送
            asyncio.create_task(
                chat_service.persist_event(message_id, event, sequence)
            )
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event["type"] in ("completed", "error"):
                break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        }
    )
```
