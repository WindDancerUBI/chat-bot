# API 接口设计文档

## 1. 接口总览

| 方法 | 路径 | 说明 | 认证 |
|------|------|------|------|
| POST | `/api/auth/register` | 用户注册 | 无 |
| POST | `/api/auth/login` | 用户登录 | 无 |
| GET | `/api/config/llm` | 获取 LLM 配置 | JWT |
| PUT | `/api/config/llm` | 更新 LLM 配置 | JWT |
| DELETE | `/api/config/llm` | 删除 LLM 配置 | JWT |
| GET | `/api/config/agent` | 获取 Agent 配置 | JWT |
| PUT | `/api/config/agent` | 更新 Agent 配置 | JWT |
| GET | `/api/conversations` | 获取会话列表 | JWT |
| POST | `/api/conversations` | 创建新会话 | JWT |
| DELETE | `/api/conversations/{id}` | 删除会话 | JWT |
| GET | `/api/conversations/{id}/messages` | 获取消息历史 | JWT |
| **POST** | **`/api/conversations/{id}/messages`** | **发送消息（SSE 流）** | JWT |
| POST | `/api/upload` | 上传附件 | JWT |
| GET | `/api/attachments/{id}` | 获取附件信息 | JWT |

---

## 2. 认证相关

### POST `/api/auth/register`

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

### POST `/api/auth/login`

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

### GET `/api/conversations`

返回当前用户的会话列表，按最后活动时间降序。

```json
// 响应 200
{
  "items": [
    {
      "id": "conv-uuid-1",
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

### POST `/api/conversations`

创建新空会话（可选，也可在发送第一条消息时自动创建）。

```json
// 请求体（可选）
{
  "title": "新会话"
}

// 响应 201
{
  "id": "conv-uuid",
  "title": "新会话",
  "status": "idle",
  "created_at": "2026-04-23T10:00:00Z"
}
```

### GET `/api/conversations/{conversation_id}/messages`

获取会话历史消息列表。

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
      "tool_calls": [
        {
          "tool": "search_web",
          "input": "Chart.js 数据可视化",
          "output": "...",
          "timestamp": "2026-04-23T10:00:30Z"
        }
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

## 4. 核心：发送消息（SSE 流）

### POST `/api/conversations/{conversation_id}/messages`

这是最核心的接口，触发 Agent 工作流，以 SSE 流返回执行过程。

**特殊情况**：如果 `conversation_id` 为字面量 `"new"`，自动创建新会话。

```
// 请求头
Content-Type: application/json
Authorization: Bearer <jwt_token>
Accept: text/event-stream

// 请求体
{
  "message": "帮我写一个 Python 爬虫，抓取 Hacker News 头条，并生成词频分析图",
  "attachment_ids": ["att-uuid-1"]   // 可选，已上传附件的 ID
}

// 响应：SSE 事件流（详见 sse-events.md）
Content-Type: text/event-stream

data: {"type": "connected", "message_id": "msg-uuid", "conversation_id": "conv-uuid"}

data: {"type": "thinking", "message": "正在分析任务..."}

data: {"type": "plan_created", "steps": [...], "total_steps": 4}

data: {"type": "step_started", "step_index": 1, ...}

... （更多事件，详见 sse-events.md）

data: {"type": "completed", "final_answer": "...", "duration_ms": 45230}
```

**错误情况**（HTTP 400/401/500）：
- 未认证：返回 HTTP 401（不走 SSE）
- LLM 未配置：返回 HTTP 400（不走 SSE）
- 会话进行中（重复请求）：返回 HTTP 409
- 工作流内部错误：通过 SSE `error` 事件推送

---

## 5. 文件上传

### POST `/api/upload`

上传一个或多个用户附件，返回 attachment ID 列表供发消息时引用。

```
// 请求（multipart/form-data）
Content-Type: multipart/form-data
Authorization: Bearer <jwt_token>

Query params:
- conversation_id: UUID（必填，关联到哪个会话）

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
from app.router.chat_router import router as chat_router
from app.router.upload_router import router as upload_router

api_router = APIRouter(prefix="/api")
api_router.include_router(user_router)
api_router.include_router(config_router)
api_router.include_router(chat_router)
api_router.include_router(upload_router)

openapi_tags = [
    {"name": "auth", "description": "用户认证"},
    {"name": "config", "description": "LLM 与 Agent 配置"},
    {"name": "chat", "description": "对话与 Agent 工作流"},
    {"name": "upload", "description": "文件上传"},
]
```
