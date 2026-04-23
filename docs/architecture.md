# 系统架构设计文档

## 1. 项目概述

Chat-Bot 是一个类 Manus 的 Web AI Agent 应用后端，基于 **FastAPI + LangChain + LangGraph** 构建。系统支持用户自定义 LLM 配置，通过 Plan Agent + ReAct Agent 协作完成复杂任务，所有执行过程通过 SSE 实时推送给前端。

---

## 2. 整体架构图

```
┌─────────────────────────────────────────────────────────────┐
│                         前端 (Next.js)                        │
│  ┌─────────────┐   ┌──────────────────────────────────────┐  │
│  │  侧边栏会话  │   │       Chat Running 主界面              │  │
│  │  历史列表    │   │  消息流 / 步骤进度 / 工具调用展示       │  │
│  └─────────────┘   └──────────────────────────────────────┘  │
└────────────────────────────┬────────────────────────────────┘
                             │ HTTP POST (发消息)
                             │ SSE (接收实时事件流)
                             │ HTTP (附件上传)
┌────────────────────────────▼────────────────────────────────┐
│                    FastAPI 后端                               │
│                                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │                  Router 层                            │   │
│  │  /api/chat  /api/config  /api/user  /api/upload      │   │
│  └──────────────────┬───────────────────────────────────┘   │
│                     │                                        │
│  ┌──────────────────▼───────────────────────────────────┐   │
│  │                Service 层                             │   │
│  │  ┌──────────────┐  ┌─────────────┐  ┌─────────────┐ │   │
│  │  │  ChatService │  │LLMBuilder   │  │UploadService│ │   │
│  │  │  (核心服务)  │  │(LLM构建器)  │  │(文件上传)   │ │   │
│  │  └──────┬───────┘  └─────────────┘  └─────────────┘ │   │
│  └─────────┼─────────────────────────────────────────────┘   │
│            │                                                  │
│  ┌─────────▼─────────────────────────────────────────────┐   │
│  │               LangGraph Agent 工作流                   │   │
│  │  ┌─────────────────────────────────────────────────┐  │   │
│  │  │  Plan Agent → ReAct Agent Loop → Summarizer     │  │   │
│  │  └─────────────────────────────────────────────────┘  │   │
│  └──────────────────────┬────────────────────────────────┘   │
└─────────────────────────┼────────────────────────────────────┘
                          │ Tool Calls
        ┌─────────────────┼──────────────────┐
        │                 │                  │
┌───────▼──────┐  ┌───────▼──────┐  ┌───────▼──────┐
│  E2B Sandbox │  │  Web Search  │  │  存储服务     │
│ (Shell/File/ │  │  (Tavily/    │  │ (腾讯COS /   │
│  Browser/    │  │   Serper)    │  │  阿里OSS)    │
│  Code Run)   │  └──────────────┘  └──────────────┘
└──────┬───────┘
       │ 沙箱资源打包上传
       └──────────────────► 存储服务
```

---

## 3. 技术栈

| 层次 | 技术选型 | 说明 |
|------|---------|------|
| Web 框架 | FastAPI | 异步 HTTP + SSE |
| Agent 编排 | LangGraph | 状态机 + 工作流管理 |
| LLM 集成 | LangChain | 统一 LLM 接口 |
| 数据库 | PostgreSQL + SQLAlchemy | 持久化存储 |
| 缓存 | Redis | 三个明确用途：① 会话运行锁（防重复请求）② SSE 断线重连事件缓存 ③ 预览沙箱心跳续期 |
| 沙箱 | E2B (e2b.dev) | 代码执行、文件操作、浏览器预览 |
| 文件存储 | 腾讯 COS / 阿里 OSS | 附件 + 沙箱产物 |
| 实时推送 | SSE (Server-Sent Events) | 工作流事件流 |
| Web 搜索 | Tavily API | 联网搜索工具 |

---

## 4. 核心模块说明

### 4.1 LLM 构建模块
- 从数据库读取用户配置的 `llm_config`（base_url、api_key、model_name、temperature、max_tokens）
- 通过 `ChatOpenAI` 兼容接口统一构建（支持 OpenAI / DeepSeek / Qwen / Claude 等任何兼容 OpenAI 协议的模型）
- 详见：[llm-builder.md](./llm-builder.md)

### 4.2 Agent 工作流模块
- **Plan Agent**：接收用户输入，生成结构化执行计划（有序步骤列表）
- **ReAct Agent**：逐步执行计划，每步可调用工具，遇到问题可触发重新规划
- **Summarizer**：所有步骤执行完毕后，汇总生成最终答案
- 详见：[agent-workflow.md](./agent-workflow.md)

### 4.3 SSE 事件流模块
- 每个 Agent 节点、工具调用、步骤变化均生成标准化 SSE 事件
- **双通道写入**：每个事件同时推送给前端（SSE）并写入 `message_events` 表（持久化）
- 前端断线重连或查看历史时，通过 `GET /api/messages/{id}/events` 接口回放全部事件
- Redis 缓存最近 100 条事件（`message:{id}:events` List），加速重连时的事件回放
- 详见：[sse-events.md](./sse-events.md)

### 4.6 Redis 用途说明
- **会话运行锁**：`SETNX conversation:{id}:lock 1 EX 3600`，防止同一会话重复发消息（替代查询 DB status 的方式，响应更快）
- **SSE 断线重连缓存**：`LPUSH message:{id}:events <event_json>`，缓存最近执行的事件，前端短暂断线重连时可从 Redis 快速获取，避免查 DB
- **预览沙箱心跳**：`SET sandbox:preview:{conversation_id} {sandbox_id} EX 600`，每次心跳续期，过期自动清理，无需定时任务

### 4.4 沙箱模块
- 使用 E2B 云沙箱，支持 Python / Node.js / Shell / 文件操作 / 浏览器
- 沙箱与会话绑定，支持跨消息持久化（通过 COS/OSS 存档恢复）
- 详见：[sandbox-guide.md](./sandbox-guide.md)

### 4.5 文件存储模块
- 用户上传附件 → 直传 COS/OSS，URL 存入数据库
- 消息执行完毕 → 打包沙箱产物 → 上传 COS/OSS → URL 存入数据库
- 详见：[file-storage.md](./file-storage.md)

---

## 5. 数据库表设计

### 现有表
- `users`：用户信息
- `configs`：用户 LLM 配置 + Agent 配置（JSONB）

### 新增表

```sql
-- 会话表
CREATE TABLE conversations (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id),
    title       TEXT,                          -- 会话标题（取第一条消息前30字）
    status      TEXT DEFAULT 'idle',           -- idle | running | completed | error
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- 消息表
CREATE TABLE messages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id),
    role            TEXT NOT NULL,             -- user | assistant | system
    content         TEXT,                      -- 消息文本内容
    plan_steps      JSONB,                     -- 本轮规划的步骤列表（仅assistant消息）
    tool_calls      JSONB,                     -- 工具调用记录（列表）
    status          TEXT DEFAULT 'pending',    -- pending | running | completed | error
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 附件表（用户上传 + 沙箱产物）
CREATE TABLE attachments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id),
    message_id      UUID REFERENCES messages(id),
    file_name       TEXT NOT NULL,
    file_size       BIGINT,
    mime_type       TEXT,
    storage_url     TEXT NOT NULL,             -- COS/OSS 完整 URL
    storage_key     TEXT NOT NULL,             -- 对象存储 Key
    source          TEXT DEFAULT 'upload',    -- upload | sandbox
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 沙箱会话表（跟踪沙箱状态与产物）
CREATE TABLE sandbox_sessions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES conversations(id) UNIQUE,
    sandbox_id          TEXT,                       -- 当前活跃 E2B sandbox ID
    snapshot_url        TEXT,                       -- 最新沙箱快照归档 URL (COS/OSS)
    snapshot_key        TEXT,                       -- 快照对象 Key
    preview_sandbox_id  TEXT,                       -- 正在预览的长驻 sandbox ID
    preview_url         TEXT,                       -- 当前有效预览 URL
    preview_expires_at  TIMESTAMPTZ,                -- 预览沙箱过期时间
    last_active_at      TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- 消息事件表（执行过程中每个 SSE 事件实时入库，支持历史回放）
CREATE TABLE message_events (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id  UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL,                  -- plan_created / tool_called / step_completed ...
    event_data  JSONB NOT NULL,                 -- 完整事件 JSON（与 SSE 推送内容一致）
    sequence    INTEGER NOT NULL,               -- 事件顺序（从 1 开始，单调递增）
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
```

---

## 6. 目录结构规划

```
app/
├── main.py
├── model/
│   ├── base.py
│   ├── user_model.py
│   ├── config_model.py
│   ├── conversation_model.py       # 新增：会话模型
│   ├── message_model.py            # 新增：消息模型
│   ├── message_event_model.py      # 新增：消息事件模型（SSE 事件持久化）
│   ├── attachment_model.py         # 新增：附件模型
│   └── sandbox_session_model.py    # 新增：沙箱会话模型
├── schema/
│   ├── config_schema.py
│   ├── user_schema.py
│   ├── chat_schema.py              # 新增：聊天相关 Schema
│   └── attachment_schema.py        # 新增：附件 Schema
├── router/
│   ├── router.py
│   ├── user_router.py
│   ├── config_router.py
│   ├── chat_router.py              # 新增：聊天路由（含 SSE）
│   └── upload_router.py            # 新增：文件上传路由
├── service/
│   ├── user_service.py
│   ├── config_service.py
│   ├── chat_service.py             # 新增：聊天主服务（调度 Agent）
│   └── upload_service.py           # 新增：文件上传服务
├── agent/                          # 新增：Agent 相关模块
│   ├── __init__.py
│   ├── builder.py                  # LLM 构建 + Agent 构建
│   ├── workflow.py                 # LangGraph 工作流定义
│   ├── state.py                    # LangGraph 状态定义
│   ├── nodes/
│   │   ├── __init__.py
│   │   ├── plan_node.py            # Plan Agent 节点
│   │   ├── execute_node.py         # ReAct Agent 执行节点
│   │   └── summarize_node.py       # 总结节点
│   └── tools/                      # 工具定义
│       ├── __init__.py
│       ├── sandbox_tools.py        # E2B 沙箱工具集
│       ├── search_tools.py         # 搜索工具
│       └── file_tools.py           # 文件工具（读取附件等）
├── sandbox/                        # 新增：沙箱管理模块
│   ├── __init__.py
│   ├── e2b_client.py              # E2B 客户端封装
│   └── snapshot.py                # 沙箱快照管理
├── storage/                        # 新增：对象存储模块（已在 lib/ 中有基础实现）
│   ├── __init__.py
│   ├── base.py                    # 存储抽象接口
│   ├── cos_storage.py             # 腾讯 COS 实现
│   └── oss_storage.py             # 阿里 OSS 实现
└── lib/
    ├── config/
    ├── handler/
    ├── logger/
    └── storage/
        ├── postgres.py
        └── redis.py
```

---

## 7. 关键依赖包（新增）

在 `pyproject.toml` 中追加：

```toml
# Agent
"langgraph>=0.2.0"
"langchain-community>=0.3.0"
"tavily-python>=0.5.0"

# Sandbox
"e2b-code-interpreter>=1.0.0"

# Object Storage
"cos-python-sdk-v5>=1.9.0"   # 腾讯 COS
"oss2>=2.18.0"                # 阿里 OSS

# Utilities
"python-multipart>=0.0.9"     # 文件上传
"aiofiles>=24.1.0"
```
