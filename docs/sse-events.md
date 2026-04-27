# SSE 事件规范文档

## 1. 概述

后端通过 **Server-Sent Events（SSE）** 将 Agent 工作流的每个阶段实时推送给前端。
前端使用 `EventSource` 或 `fetch` + `ReadableStream` 订阅事件流，渲染 Session Running 页面。

前端展示约定：

- 会话消息上方的**步骤列表**只展示 assistant message 对应的 `message_steps`（接口层可聚合返回为 `plan_steps`）
- 会话消息区域展示该 assistant message 对应的关键事件时间线：运行中来自 Redis Stream，终态后来自持久化 `message_events`
- 因此，`message_steps` 是步骤栏状态表，`message_events` 是消息区域时间线；不要靠回放全量事件来重建步骤栏

---

## 2. 连接方式

### 2.1 发送消息与建立事件流

```http
POST /api/sessions/{session_id}/messages
Content-Type: application/json
Authorization: Bearer <jwt_token>

{
  "message": "用户输入的内容",
  "attachment_ids": ["uuid1", "uuid2"]  // 可选，已上传附件的ID列表
}

响应 202：
{
  "assistant_message_id": "msg-uuid",
  "job_id": "job-uuid",
  "status": "queued",
  "stream_url": "/api/sessions/{session_id}/messages/msg-uuid/events/stream?after_sequence=0"
}
```

随后前端单独订阅：

```http
GET /api/sessions/{session_id}/messages/{message_id}/events/stream?after_sequence=0
Accept: text/event-stream
```

### 2.2 SSE 数据格式

每条 SSE 消息统一格式（JSON）：

```js
data: {JSON 对象}\n\n
```

### 2.3 通用字段约定

所有运行态事件建议统一带上以下公共字段：

```json
{
  "type": "tool_called",
  "sequence": 12,
  "status": "running",
  "timestamp": "2026-04-23T10:00:50Z"
}
```

其中：

- `sequence`：消息内单调递增序号，由 SessionService 维护
- `status`：当前消息状态快照，建议值为 `queued` / `running` / `waiting_tool` / `completed` / `error` / `cancelled`
- `timestamp`：事件产生时间

### 2.4 UI 渲染约定

- `plan_created` / `plan_updated`：更新顶部步骤栏整体快照，同时进入消息区域事件流
- `step_started` / `step_completed` / `step_failed`：更新顶部步骤栏中对应步骤状态，同时进入消息区域事件流
- `thinking` / `tool_called` / `tool_result` / `attachments_uploaded`：持久化到消息区域事件流
- `answer_chunk` 只适合作为实时 SSE 瞬态事件，不写入 `message_events`；历史恢复以 `messages.content` 和终态事件为准
- 前端重新登录时，优先读取 `message_steps`（或后端聚合后的 `plan_steps`）渲染步骤栏，再读取 `message_events` 渲染消息区域

---

## 3. 事件类型完整定义

### 3.1 `queued` — 消息已入队

发消息接口返回 202 后写入，表示后台任务已经创建。

```json
{
  "type": "queued",
  "message_id": "uuid-string",
  "session_id": "uuid-string",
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

该事件除了进入 `message_events` 时间线外，还需要同步写入 `message_steps`，供顶部步骤栏直接读取。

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

该事件发送后，需要覆盖 `message_steps`，保证顶部步骤栏总是反映最新计划。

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

同时更新对应 `message_steps.status = running`。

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

同时更新对应 `message_steps.status = completed` 以及 `result_summary`。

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

同时更新对应 `message_steps.status = failed`。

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

ReAct Agent 调用工具时发送，展示在消息区域事件流中。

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
| `ensure_uv`            | 检查或安装 uv     | `terminal`  |
| `ensure_nvm`           | 检查或安装 nvm    | `terminal`  |
| `use_python_version`   | 切换 Python 版本  | `terminal`  |
| `use_node_version`     | 切换 Node.js 版本 | `terminal`  |
| `write_file`           | 写入文件          | `file-edit` |
| `read_sandbox_file`    | 读取文件          | `file`      |
| `list_sandbox_files`   | 查看文件列表      | `folder`    |
| `browse_web`           | 浏览网页          | `globe`     |
| `start_preview_server` | 启动预览服务      | `globe`     |
| `search_web`           | 搜索网络          | `search`    |
| `read_attachment`      | 读取附件          | `paperclip` |
| `download_attachment_to_sandbox` | 下载附件到沙箱 | `download` |
| `upload_sandbox_file`  | 上传沙箱文件      | `upload`    |
| `upload_sandbox_archive` | 上传沙箱快照    | `archive`   |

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

### 3.12 `answer_chunk` — 最终答案流式 token（瞬态）

如后续启用前端逐字显示，可由 Summarizer 节点在当前 SSE 连接内逐 token 发送。

```json
{
  "type": "answer_chunk",
  "content": "已成功创建",
  "timestamp": "2026-04-23T10:02:00Z"
}
```

前端收到连续 `answer_chunk` 后，可以将 `content` 拼接渲染为运行中的 Markdown 回复。

该事件只用于当前 SSE 连接的实时体验，不写入 `message_events`，也不参与历史回放。最终回答只持久化到 `messages.content`，终态 `completed` / `error` 事件中也会带完整 `final_answer` 或错误摘要。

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
  "final_answer": "完整的最终回复内容",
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
  └── data: {"type": "completed", "final_answer": "我已成功创建了一个数据可视化网页...", ...}

后处理
  └── data: {"type": "attachments_uploaded", "files": [...]}
```

---

## 5. 事件持久化与历史回放（Redis Stream 实时源 + PostgreSQL 历史源）

### 5.1 设计思路

SSE 事件流本身是一次性的，但消息执行必须是**可持续、可回放、与页面连接解耦**的。因此本方案采用 Redis Stream 作为实时事件源，PostgreSQL 作为终态历史源：

- Worker 执行过程中，关键状态事件先写入 Redis Stream
- 高频文本增量（如 `answer_chunk`）不写入数据库，只允许作为实时 SSE 瞬态事件；最终答案写入 `messages.content`
- 当消息进入 `completed` / `failed` / `cancelled` 等终态时，再将当前消息的关键事件批量归档到 `message_events`
- `workflow_jobs` 负责后台执行、状态跟踪和失败重试
- SSE 订阅端不参与执行；建立连接时先补齐历史，再通过 Redis Stream 阻塞读取新事件
- 用户关闭页面后，后台 worker 继续运行；重新登录时直接回放历史消息和历史事件
- 如果用户重试同一条失败或取消的 assistant message，服务端会先删除该 message 旧的 `message_steps` 与 `message_events`，再从 `queued` 重新开始；历史回放只针对最新这一轮执行
- 因为旧事件会被清空，所以重试后的第一条事件仍然是 `queued`，`sequence` 从 1 重新开始

这样可以避免运行中持续轮询 PostgreSQL，也避免把工作流生命周期绑在 HTTP 请求上，同时仍然保留终态后的稳定历史回放。

### 5.2 单通道写入与读取流程

```
用户 POST 发消息
         │
         ▼
SessionService.create_message_job()
  ├── INSERT user message
  ├── INSERT assistant message(status=queued)
  ├── INSERT workflow_jobs(status=queued)
  └── XADD Redis Stream(type=queued, sequence=1)
         │
         ▼
Workflow Worker 抢占任务（FOR UPDATE SKIP LOCKED）
         │
         ▼
LangGraph 工作流执行
         │
         ▼
SessionService.publish_event()
  ├── XADD Redis Stream
  ├── UPDATE messages.status
  └── UPDATE workflow_jobs.status / updated_at
         │
         └── 若命中终态事件：批量 INSERT INTO message_events
         │
         ├──────────────► GET /events        （历史回放，必要时补 Redis）
         └──────────────► GET /events/stream （SSE + Redis Stream 阻塞订阅）
```

`sequence` 字段从 1 开始单调递增，并对 `(message_id, sequence)` 建唯一约束。由于同一条 message 同时只允许一个活跃 worker，事件顺序可以由该 worker 本地维护；恢复执行时从数据库中的最大 `sequence` 续接。

### 5.3 历史事件回放接口

```http
GET /api/sessions/{session_id}/messages/{message_id}/events
Authorization: Bearer <jwt_token>

响应 200：
{
  "message_id": "uuid-string",
  "events": [
    { "sequence": 1, "event_type": "queued", "status": "queued", "event_data": {...}, "created_at": "..." },
    { "sequence": 2, "event_type": "thinking", "status": "running", "event_data": {...}, "created_at": "..." },
    ...
  ]
}
```

前端在渲染历史消息详情时，直接调用该接口获取事件序列，按 `sequence` 升序回放，即可还原执行过程的关键步骤。若消息仍未终态，接口会在已归档历史之后补上 Redis 中尚未归档的事件。最终 assistant 回复正文从消息详情的 `content` 字段读取，不从 `answer_chunk` 回放拼接。

### 5.4 断线重连机制

前端重连时只需要记住自己已经消费到的 `last_sequence`：

1. 调用 `GET /events/stream?after_sequence=<last_sequence>`
2. 服务端先补齐数据库中大于该序号的所有持久化事件
3. 若消息仍处于 `queued/running`，继续轮询数据库获取新事件
4. 若已出现 `completed/error/cancelled` 终态事件且无新数据，关闭 SSE 连接

当前阶段推荐直接用数据库轮询实现增量订阅；如果后期连接数增大，再考虑用 PostgreSQL `LISTEN/NOTIFY` 降低轮询延迟。

---

## 6. 前端实现参考

```typescript
// 1) 发送消息：只负责创建消息和后台任务
async function startSessionMessage(sessionId: string, message: string) {
  const response = await fetch(`/api/sessions/${sessionId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
    },
    body: JSON.stringify({ message }),
  });

  const accepted = await response.json();
  return accepted;
}

// 2) 订阅 SSE：只读取 assistant message 的增量事件
async function streamMessageEvents(sessionId: string, messageId: string, afterSequence = 0) {
  const response = await fetch(
    `/api/sessions/${sessionId}/messages/${messageId}/events/stream?after_sequence=${afterSequence}`,
    {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'text/event-stream',
      },
    }
  );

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

// 3) 页面恢复时：先拉历史，再从最后一个 sequence 续订
async function resumeMessage(sessionId: string, messageId: string) {
  const history = await fetch(
    `/api/sessions/${sessionId}/messages/${messageId}/events`,
    { headers: { 'Authorization': `Bearer ${token}` } }
  ).then((r) => r.json());

  const lastSequence = history.events.at(-1)?.sequence ?? 0;
  replayHistory(history.events);

  if (!isTerminalEvent(history.events.at(-1))) {
    await streamMessageEvents(sessionId, messageId, lastSequence);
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
# app/router/session_router.py

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from app.service.session_service import SessionService
import asyncio
import json

router = APIRouter(prefix="/api/sessions", tags=["session"])

@router.post("/{session_id}/messages", status_code=202)
async def send_message(
    session_id: uuid.UUID,
    payload: SendMessageSchema,
    current_user: UserModel = Depends(get_current_user),
    session_service: SessionService = Depends(get_session_service),
):
  return await session_service.create_message_job(
    session_id=session_id,
    user_id=current_user.id,
    user_input=payload.message,
    attachment_ids=payload.attachment_ids or [],
    )

@router.get("/{session_id}/messages/{message_id}/events/stream")
async def stream_message_events(
  session_id: uuid.UUID,
  message_id: uuid.UUID,
  after_sequence: int = 0,
  current_user: UserModel = Depends(get_current_user),
  session_service: SessionService = Depends(get_session_service),
):
  async def event_generator():
    last_sequence = after_sequence

    while True:
      events = await session_service.list_events_since(
        session_id=session_id,
        message_id=message_id,
        user_id=current_user.id,
        after_sequence=last_sequence,
      )

      for event in events:
        last_sequence = event["sequence"]
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

      if await session_service.is_message_terminal(
        session_id=session_id,
        message_id=message_id,
        user_id=current_user.id,
      ) and not events:
        break

      await asyncio.sleep(1)

  return StreamingResponse(
    event_generator(),
    media_type="text/event-stream",
    headers={
      "Cache-Control": "no-cache",
      "X-Accel-Buffering": "no",
      "Connection": "keep-alive",
    },
  )
```
