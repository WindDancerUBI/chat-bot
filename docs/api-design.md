# API 接口设计文档

## 1. 接口总览

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | `/api/user/register` | 用户注册 | 无 |
| POST | `/api/user/login` | 用户登录 | 无 |
| GET | `/api/config/llm` | 获取 LLM 配置 | JWT |
| PUT | `/api/config/llm` | 更新 LLM 配置 | JWT |
| DELETE | `/api/config/llm` | 删除 LLM 配置 | JWT |
| GET | `/api/config/agent` | 获取 Agent 配置 | JWT |
| PUT | `/api/config/agent` | 更新 Agent 配置 | JWT |
| GET | `/api/sessions` | 获取会话列表 | JWT |
| POST | `/api/sessions` | 创建新会话 | JWT |
| DELETE | `/api/sessions/{id}` | 删除会话 | JWT |
| GET | `/api/sessions/{id}/messages` | 获取消息历史 | JWT |
| POST | `/api/sessions/{id}/messages` | 发送消息并创建后台任务 | JWT |
| POST | `/api/sessions/{id}/messages/{message_id}/retry` | 重试失败或已取消的消息 | JWT |
| GET | `/api/sessions/{id}/messages/{message_id}/events` | 获取消息事件历史 | JWT |
| GET | `/api/sessions/{id}/messages/{message_id}/events/stream` | 订阅消息事件 SSE | JWT |
| POST | `/api/upload` | 上传附件 | JWT |
| GET | `/api/attachments/{id}` | 获取附件信息 | JWT |

---

## 2. 认证相关

### POST `/api/user/register`

```json
// 请求体
{
  "username": "winddancer",
  "email": "user@example.com",
  "password": "SecurePass123!"
}

// 响应 201
{
  "id": "uuid",
  "username": "winddancer",
  "email": "user@example.com",
  "created_at": "2026-04-23T10:00:00Z"
}
```

### POST `/api/user/login`

```json
// 请求体
{
  "email": "user@example.com",
  "password": "SecurePass123!"
}

// 响应 200
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_in": 86400
}
```

---

## 3. 会话管理

### GET `/api/sessions`

返回当前用户的会话列表，按最后活动时间降序。

```json
// 响应 200
{
  "items": [
    {
      "id": "session-uuid-1",
      "title": "创建数据可视化网页",
      "status": "completed",
      "last_message": "已成功创建...",
      "created_at": "2026-04-23T10:00:00Z",
      "updated_at": "2026-04-23T10:05:00Z"
    }
  ],
  "total": 1
}
```

### POST `/api/sessions`

创建新空会话（可选，也可在发送第一条消息时自动创建）。

```json
// 请求体（可选）
{
  "title": "新会话"
}

// 响应 201
{
  "id": "session-uuid",
  "title": "新会话",
  "status": "idle",
  "created_at": "2026-04-23T10:00:00Z"
}
```

### GET `/api/sessions/{session_id}/messages`

获取会话历史消息列表。

说明：

- assistant 消息中的 `plan_steps` 只用于会话消息上方的步骤列表；该字段由后端从 `message_steps` 聚合生成
- 工具调用、思考过程、执行事件不放在 message 对象里，统一通过 `/events` 或 `/events/stream` 获取并展示在消息区域

```json
// 响应 200
{
  "items": [
    {
      "id": "msg-uuid-1",
      "role": "user",
      "content": "帮我创建一个数据可视化网页",
      "attachments": [],
      "created_at": "2026-04-23T10:00:00Z"
    },
    {
      "id": "msg-uuid-2",
      "role": "assistant",
      "content": "已成功创建一个交互式数据可视化网页...",
      "plan_steps": [
        {"index": 1, "description": "搜索库", "status": "completed"},
        {"index": 2, "description": "创建文件", "status": "completed"}
      ],
      "attachments": [
        {
          "id": "att-uuid-1",
          "file_name": "project.zip",
          "url": "https://...",
          "source": "sandbox",
          "size": 15360
        }
      ],
      "preview_urls": ["https://3000-abc.e2b.dev"],
      "created_at": "2026-04-23T10:05:00Z"
    }
  ],
  "total": 2
}
```

---

## 4. 核心：发送消息（入队）

### POST `/api/sessions/{session_id}/messages`

这是最核心的接口，用于创建 user message、assistant 占位消息和后台工作流任务。接口本身不承载工作流执行生命周期。

**特殊情况**：如果 `session_id` 为字面量 `"new"`，自动创建新会话。

```json
// 请求头
Content-Type: application/json
Authorization: Bearer <jwt_token>

// 请求体
{
  "message": "帮我写一个 Python 爬虫，抓取 Hacker News 头条，并生成词频分析图",
  "attachment_ids": ["att-uuid-1"]
}

// 响应 202
{
  "session_id": "session-uuid",
  "user_message_id": "user-msg-uuid",
  "assistant_message_id": "assistant-msg-uuid",
  "job_id": "job-uuid",
  "status": "queued",
  "events_url": "/api/sessions/session-uuid/messages/assistant-msg-uuid/events",
  "stream_url": "/api/sessions/session-uuid/messages/assistant-msg-uuid/events/stream?after_sequence=0"
}
```

**错误情况**（HTTP 400/401/409）：
- 未认证：返回 HTTP 401（不走 SSE）
- LLM 未配置：返回 HTTP 400（不走 SSE）
- 会话进行中（重复请求）：返回 HTTP 409
- 工作流内部错误：先写入 Redis Stream，并在消息进入终态时归档到 `message_events`，由历史接口和 SSE 订阅接口返回

补充约定：

- 如果对同一条失败或取消的 assistant message 发起“重试”，服务端会先清空这条 message 旧的 `message_steps` 与 `message_events`，再把它重新置为 `queued`
- 因此前端看到的始终是这条 message 最新一轮执行结果；旧失败轨迹不保留

### POST `/api/sessions/{session_id}/messages/{message_id}/retry`

重试同一条失败或已取消的 assistant message。该接口不创建新的 message，而是把现有 message 重置为“第一次发送”状态后重新入队。

```json
// 请求头
Content-Type: application/json
Authorization: Bearer <jwt_token>

// 请求体（可空）
{}

// 响应 202
{
  "session_id": "session-uuid",
  "assistant_message_id": "assistant-msg-uuid",
  "job_id": "job-uuid",
  "status": "queued",
  "events_url": "/api/sessions/session-uuid/messages/assistant-msg-uuid/events",
  "stream_url": "/api/sessions/session-uuid/messages/assistant-msg-uuid/events/stream?after_sequence=0"
}
```

处理规则：

- 仅允许 `failed` 或 `cancelled` 状态的 assistant message 重试
- 重试前若当前 session 已存在 `queued` / `running` / `retrying` 任务，返回 HTTP 409
- 服务端先删除该 message 原有的 `message_steps`、`message_events` 以及 Redis Stream 中该 message 的运行态事件
- 然后重置 `messages.content`、`messages.status`、`current_step_index`、`total_steps`、`error_summary`、`started_at`、`finished_at`
- 同时重置关联 `workflow_job.status=queued`，并清空 `started_at`、`finished_at`、`error`
- 重试执行时，沙箱从该 session 最近一次成功保存的快照恢复；失败执行留下但未持久化的临时状态不保留
- 新一轮执行从 `sequence=1` 重新写入 `queued` 事件，因此历史事件接口只返回最新一轮执行轨迹

错误情况：

- message 不存在，返回 HTTP 404
- message 不属于当前用户的 session，返回 HTTP 403
- message 不是 assistant 或状态不是 `failed` / `cancelled`，返回 HTTP 400
- 当前 session 已有活动任务，返回 HTTP 409

### GET `/api/sessions/{session_id}/messages/{message_id}/events/stream`

订阅指定 assistant message 的增量事件流。客户端可携带 `after_sequence`，从某个事件序号之后继续接收。

```http
GET /api/sessions/session-uuid/messages/assistant-msg-uuid/events/stream?after_sequence=12
Authorization: Bearer <jwt_token>
Accept: text/event-stream

响应 200：
Content-Type: text/event-stream

data: {"sequence": 13, "type": "step_started", "status": "running", ...}
data: {"sequence": 14, "type": "tool_called", "status": "running", ...}
data: {"sequence": 15, "type": "completed", "status": "completed", ...}
```

说明：

- SSE 订阅接口只负责读取事件，不负责启动工作流
- SSE 在建立连接时会先补齐 `after_sequence` 之后的历史事件，再通过 Redis Stream 阻塞读取新事件，不再轮询 PostgreSQL
- 如果用户离开页面，后台 worker 继续运行
- 用户重新登录后，可先读取历史消息；若消息仍在执行中，历史事件接口会补上 Redis 中尚未归档的事件，再用 `after_sequence` 继续订阅

### GET `/api/sessions/{session_id}/messages/{message_id}/events`

获取指定消息的完整历史事件，用于历史回放、重新登录恢复、调试面板展示。

```json
{
  "message_id": "assistant-msg-uuid",
  "events": [
    {"sequence": 1, "event_type": "queued", "status": "queued", "event_data": {...}},
    {"sequence": 2, "event_type": "plan_created", "status": "running", "event_data": {...}}
  ]
}
```

说明：

- 这个接口返回的是消息区域需要展示的关键事件时间线
- 若消息已经终态，数据来自 PostgreSQL `message_events`
- 若消息仍在执行中，接口会在 PostgreSQL 历史之后自动补上 Redis Stream 中尚未归档的事件
- `tool_called` / `tool_result` / `thinking` 等关键过程事件都在这里
- `answer_chunk` 属于实时 SSE 瞬态事件，不写入数据库；历史消息正文读取 `messages.content`
- 顶部步骤栏不要依赖回放全量事件重建，而是优先读取由 `message_steps` 聚合得到的 `plan_steps`

---

## 5. 文件上传

### POST `/api/upload`

上传一个或多个用户附件，返回 attachment ID 列表供发消息时引用。

```
// 请求（multipart/form-data）
Content-Type: multipart/form-data
Authorization: Bearer <jwt_token>

Query params:
- session_id: UUID（必填，关联到哪个会话）

Form fields:
- files: 文件内容（binary，可重复多次，最多 10 个）

// 限制：
// - 每次最多 10 个文件
// - 单文件最大 50MB
// - 不允许 .exe / .sh / .bat 等可执行文件

// 响应 200
{
  "data": [
    {
      "id": "att-uuid-1",
      "file_name": "data.csv",
      "file_size": 102400,
      "mime_type": "text/csv",
      "storage_url": "https://cos.../uploads/user-id/conv-id/uuid_data.csv",
      "created_at": "2026-04-23T10:00:00Z"
    },
    {
      "id": "att-uuid-2",
      "file_name": "report.pdf",
      "file_size": 204800,
      "mime_type": "application/pdf",
      "storage_url": "https://cos.../uploads/user-id/conv-id/uuid_report.pdf",
      "created_at": "2026-04-23T10:00:01Z"
    }
  ],
  "msg": "上传成功，共 2 个文件"
}
```

### GET `/api/attachments/{attachment_id}`

获取附件详情（含预签名下载 URL）。

```json
// 响应 200
{
  "id": "att-uuid",
  "file_name": "data.csv",
  "file_size": 102400,
  "mime_type": "text/csv",
  "download_url": "https://cos.../...?sign=xxx&expires=3600",
  "source": "upload",
  "created_at": "2026-04-23T10:00:00Z"
}
```

---

## 6. 配置接口

### GET `/api/config/llm`

```json
// 响应 200
{
  "base_url": "https://api.deepseek.com/v1",
  "api_key_masked": "sk-x****xxxx",
  "model_name": "deepseek-chat",
  "temperature": 0.7,
  "max_tokens": 4096
}
```

### PUT `/api/config/llm`

```json
// 请求体
{
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "sk-xxxxxxxxxxxxxxxx",
  "model_name": "deepseek-chat",
  "temperature": 0.7,
  "max_tokens": 4096
}

// 响应 200 (同 GET，api_key 脱敏)
```

---

## 7. 错误响应格式

所有错误统一格式：

```json
// HTTP 4xx / 5xx
{
  "code": "NOT_FOUND",
  "message": "会话不存在",
  "detail": null
}
```

**错误码列表**：

| HTTP 状态码 | code | 说明 |
|------------|------|------|
| 400 | `VALIDATION_ERROR` | 请求参数验证失败 |
| 400 | `LLM_NOT_CONFIGURED` | LLM 未配置 |
| 401 | `UNAUTHORIZED` | 未认证或 Token 过期 |
| 403 | `FORBIDDEN` | 无权限访问该资源 |
| 404 | `NOT_FOUND` | 资源不存在 |
| 409 | `CONFLICT` | 会话正在执行中，不能重复请求 |
| 413 | `FILE_TOO_LARGE` | 上传文件超过大小限制 |
| 429 | `RATE_LIMITED` | 请求过于频繁 |
| 500 | `INTERNAL_ERROR` | 服务内部错误 |

---

## 8. 接口版本与路由注册

```python
# app/router/router.py

from fastapi import APIRouter
from app.router.user_router import router as user_router
from app.router.config_router import router as config_router
from app.router.session_router import router as session_router
from app.router.upload_router import router as upload_router

api_router = APIRouter(prefix="/api")
api_router.include_router(user_router)
api_router.include_router(config_router)
api_router.include_router(session_router)
api_router.include_router(upload_router)

openapi_tags = [
    {"name": "auth", "description": "用户认证"},
    {"name": "config", "description": "LLM 与 Agent 配置"},
    {"name": "session", "description": "会话消息与 Agent 工作流"},
    {"name": "upload", "description": "文件上传"},
]
```
