# 系统架构设计文档

## 1. 项目概述

Chat-Bot 是一个类 Manus 的 Web AI Agent 应用后端，基于 **FastAPI + LangChain + LangGraph** 构建。系统支持用户自定义 LLM 配置，通过 Plan Agent + ReAct Agent 协作完成复杂任务。

在新的执行模型下，**发消息、后台执行、实时订阅彻底解耦**：

- 发消息接口只负责创建消息和入队任务
- worker 被入队信号唤醒后从 PostgreSQL `workflow_jobs` 中抢占任务并持续执行
- 关键状态事件先写入 Redis Stream；高频文本增量仍然只作为瞬态 SSE 事件
- 当消息进入终态（`completed` / `failed` / `cancelled`）时，再将本轮关键事件批量写入 PostgreSQL `message_events`
- 前端通过 SSE 订阅 Redis Stream 实时事件，重新登录后通过历史接口回放 PostgreSQL 已落库事件；若消息仍在执行中，历史接口会自动补上 Redis 中尚未落库的事件

因此，用户离开页面、断开 SSE、重新登录，都不会中断后端工作流。

---

## 2. 整体架构图

```
┌──────────────────────────────────────────────────────────────┐
│                        前端 (Next.js)                        │
│  ┌─────────────┐   ┌──────────────────────────────────────┐  │
│  │  侧边栏会话  │   │      Session Running 主界面            │  │
│  │  历史列表    │   │  顶部步骤栏 / 下方消息事件区            │  │
│  └─────────────┘   └──────────────────────────────────────┘  │
└──────────────┬───────────────────────────────┬───────────────┘
         │ HTTP POST（创建消息并入队）     │ HTTP GET / SSE（订阅事件）
         │ HTTP（附件上传）               │ HTTP GET（历史消息/历史事件）
┌──────────────▼───────────────────────────────▼───────────────┐
│                         FastAPI 后端                          │
│                                                               │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │ Router 层                                               │  │
│  │ /api/sessions /api/sessions/*/messages /api/upload     │  │
│  └──────────────────┬──────────────────────────────────────┘  │
│                     │                                         │
│  ┌──────────────────▼──────────────────────────────────────┐  │
│  │ Service 层                                              │  │
│  │ SessionService / WorkflowJobService / UploadService     │  │
│  └──────────────────┬──────────────────────────────────────┘  │
└──────────────┬──────┴───────────────────────────────┬─────────┘
         │                                      │
         │ 读取/写入                             │ 抢占任务
         │                                      │
      ┌────────▼────────┐                    ┌────────▼────────┐
      │   PostgreSQL    │                    │ Workflow Worker │
      │ sessions   │                    │ 信号唤醒后抢占  │
      │ messages        │◄───────────────────┤ jobs 并执行     │
      │ message_events  │   终态归档 / 历史   │ LangGraph       │
      │ workflow_jobs   │                    └────────┬────────┘
      └────────┬────────┘                             │ Tool Calls
         │                                      │
         │ 历史回放                             │
     ┌──────▼──────┐         ┌──────────────┐  ┌───▼─────────┐
     │ Redis Stream │◄────────┤  E2B Sandbox │  │  存储服务    │
     │ 实时事件总线  │         │ Browser/File │  │ 腾讯COS/OSS │
     └──────┬──────┘         │ Shell/Code   │  └─────────────┘
            │                └──────────────┘
            │ SSE 阻塞订阅 / 断线续读
     ┌──────▼──────┐
     │ SSE 订阅端   │
     │ 从 Stream 读 │
     └─────────────┘
```

---

## 3. 技术栈

| 层次 | 技术选型 | 说明 |
|------|---------|------|
| Web 框架 | FastAPI | 异步 HTTP + SSE |
| Agent 编排 | LangGraph | 状态机 + 工作流管理 |
| LLM 集成 | LangChain | 统一 LLM 接口 |
| 数据库 | PostgreSQL + SQLAlchemy | 持久化存储 + 任务队列 + 终态事件归档 |
| 实时事件总线 | Redis Stream | 事件序列、阻塞订阅、运行中断线恢复 |
| 后台执行 | Worker | 入队信号唤醒后从 `workflow_jobs` 抢占任务，保证离线继续执行 |
| 沙箱 | E2B (e2b.dev) | 代码执行、文件操作、浏览器预览 |
| 文件存储 | 腾讯 COS / 阿里 OSS | 附件 + 沙箱产物 |
| 实时推送 | SSE (Server-Sent Events) + Redis Stream | 实时订阅、断线续读、终态后切换历史回放 |
| Web 搜索 | Sandbox Browser Search | 在 E2B Playwright 浏览器中执行公开网页搜索 |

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

### 4.2.1 前端展示分层
- **顶部步骤栏**：展示当前 assistant 消息的 `message_steps`（接口层可聚合返回为 `plan_steps`），用于稳定显示规划步骤及其当前状态
- **消息事件区**：展示该 assistant 消息对应的关键事件时间线。消息执行中优先来自 Redis Stream，终态后来自 PostgreSQL `message_events`；实时 `answer_chunk` 不进入历史事件表
- 也就是说，步骤栏是“步骤状态表”，事件区是“执行时间线表”；两者都围绕同一条 assistant message 展开，但数据来源不同

### 4.3 SSE 事件流模块
- 每个 Agent 节点、工具调用、步骤变化均生成标准化 SSE 事件
- Redis Stream 是关键执行事件的实时事实来源，PostgreSQL `message_events` 是终态后的历史事实来源，最终回答以 `messages.content` 为准
- `plan_created` / `plan_updated` 在写入事件的同时，要同步写入或覆盖 `message_steps`
- `step_started` / `step_completed` / `step_failed` 在写入事件的同时，要同步更新对应 `message_steps.status`
- `tool_called` / `tool_result` / `thinking` 等事件只进入事件流与终态归档，不再冗余保存到 `messages` 表
- `answer_chunk` 如需逐字体验，只能作为实时 SSE 瞬态事件；断线重连或查看历史时不回放 chunk，直接读取 assistant message 的 `content`
- 前端断线重连或查看历史时，通过 `GET /api/sessions/{session_id}/messages/{id}/events` 回放历史事件；若消息仍在执行中，接口会自动补齐 Redis Stream 中尚未归档的事件
- `GET /api/sessions/{session_id}/messages/{id}/events/stream` 先补齐 `after_sequence` 之后的历史，再基于 Redis Stream 阻塞订阅新事件，不再轮询数据库
- 用户离开页面不会取消后台工作流；重新登录后仍可读取完整消息和事件历史
- 详见：[sse-events.md](./sse-events.md)

### 4.6 后台任务与并发控制
- 发消息接口只负责在一个事务里创建 `messages` + `workflow_jobs` 记录，不直接绑定工作流执行生命周期
- `messages` 是执行聚合根：一条 assistant message 拥有自己的 step 集合和事件时间线
- 发消息 / 重试成功入队后通过进程内信号唤醒 Worker，避免空闲时持续查询 Neon 等 Serverless PostgreSQL
- Worker 通过 `FOR UPDATE SKIP LOCKED` 抢占 `workflow_jobs`，确保同一条消息同一时刻只有一个执行者
- 通过 `workflow_jobs(session_id)` 的部分唯一索引，保证同一会话同一时刻最多只有一条正在排队/执行的消息
- 任务执行期间持续更新 `status` / `started_at` / `finished_at` / `updated_at`；若任务异常中断，可在服务启动或巡检任务中将长时间未完成的任务重置为 `retrying`
- 用户对同一条失败或取消的 assistant message 发起重试时，后端会先删除该 message 旧的 `message_steps` 与 `message_events`，再把 `messages` / `workflow_jobs` 重置为 `queued`，整轮执行按“第一次发送这条消息”处理
- 重试不创建新的 message_id，因此前端引用的消息卡片与详情面板保持不变；但该 message 的步骤栏与事件区会被整轮新执行结果覆盖
- 重试时的沙箱恢复基线不是失败执行的瞬时状态，而是该 session 最近一次成功持久化的快照；这能保证重试从稳定环境重新开始
- 会话是否允许继续发消息，直接以数据库中的 `workflow_jobs.status` 判断，不依赖外部锁服务
- 预览沙箱续期与失效时间直接记录在 `sandbox_sessions.preview_expires_at` 中，通过懒检查或定时清理处理

### 4.4 沙箱模块
- 使用 E2B 云沙箱，支持 Python / Node.js / Shell / 文件操作 / 浏览器
- 沙箱与会话绑定，支持跨消息持久化（通过 COS/OSS 存档恢复）
- 通过 `ensure_nvm()`、`use_node_version()`、依赖安装和 `start_preview_server()`，当前架构支持在沙箱中生成并运行 React / Next.js / Vite 等 Node.js 网站应用
- 前端用户可直接访问沙箱返回的 HTTPS 预览 URL；对静态站点和开发服务器模式都适用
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
CREATE TABLE sessions (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL REFERENCES users(id),
    title            TEXT,                         -- 会话标题（取第一条用户消息前30字）
    last_message_at  TIMESTAMPTZ,                 -- 用于会话列表排序
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- 消息表（执行聚合根）
CREATE TABLE messages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id     UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    reply_to_message_id UUID REFERENCES messages(id) ON DELETE SET NULL,
    sequence            INTEGER NOT NULL,           -- 会话内顺序，便于稳定排序
    role                TEXT NOT NULL,              -- user | assistant | system
    content             TEXT,                       -- assistant 为最终回答，user 为原始输入
    status              TEXT NOT NULL DEFAULT 'created',
                                               -- created | queued | planning | running | completed | failed | cancelled
    current_step_index  INTEGER,
    total_steps         INTEGER,
    error_summary       TEXT,
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (session_id, sequence)
);

-- 消息步骤表（顶部步骤栏的数据来源）
CREATE TABLE message_steps (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id      UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    step_index      INTEGER NOT NULL,
    title           TEXT,
    description     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending', -- pending | running | completed | failed | skipped
    result_summary  TEXT,
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (message_id, step_index)
);

-- 附件表（用户上传 + 沙箱产物）
CREATE TABLE attachments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES sessions(id),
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
    session_id     UUID NOT NULL REFERENCES sessions(id) UNIQUE,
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
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id      UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    step_id         UUID REFERENCES message_steps(id) ON DELETE SET NULL,
    event_type      TEXT NOT NULL,                  -- queued / thinking / agent_note / tool_called / tool_result / step_completed ...
    source          TEXT NOT NULL,                  -- planner | executor | tool | assistant | system
    message_status  TEXT NOT NULL,                  -- queued | planning | running | completed | failed | cancelled
    display_text    TEXT,                           -- 中间区域可直接展示的摘要文案
    event_data      JSONB NOT NULL,                 -- 完整事件 JSON（消息事件区直接消费）
    sequence        BIGINT NOT NULL,                -- 事件顺序（从 1 开始，单调递增）
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (message_id, sequence)
);

-- 后台工作流任务表（任务队列 + 执行状态 + 重试）
CREATE TABLE workflow_jobs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    message_id       UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE UNIQUE,
    status           TEXT NOT NULL DEFAULT 'queued', -- queued | running | retrying | completed | failed | cancelled
    attempt          INTEGER NOT NULL DEFAULT 0,
    started_at       TIMESTAMPTZ,
    finished_at      TIMESTAMPTZ,
    error            TEXT,
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX uq_workflow_jobs_active_per_session
ON workflow_jobs (session_id)
WHERE status IN ('queued', 'running', 'retrying');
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
│   ├── session_model.py       # 新增：会话模型
│   ├── message_model.py            # 新增：消息模型
│   ├── message_step_model.py       # 新增：消息步骤模型（顶部步骤栏）
│   ├── message_event_model.py      # 新增：消息事件模型（SSE 事件持久化）
│   ├── workflow_job_model.py       # 新增：后台工作流任务模型
│   ├── attachment_model.py         # 新增：附件模型
│   └── sandbox_session_model.py    # 新增：沙箱会话模型
├── schema/
│   ├── config_schema.py
│   ├── user_schema.py
│   ├── session_schema.py           # 新增：会话消息相关 Schema
│   └── attachment_schema.py        # 新增：附件 Schema
├── router/
│   ├── router.py
│   ├── user_router.py
│   ├── config_router.py
│   ├── session_router.py           # 新增：会话消息路由（含 SSE）
│   └── upload_router.py            # 新增：文件上传路由
├── service/
│   ├── user_service.py
│   ├── config_service.py
│   ├── session_service.py          # 新增：会话主服务（创建消息 / 入队 / 会话读取）
│   ├── message_service.py          # 新增：消息历史 / 详情 / 事件读取
│   ├── workflow_job_service.py     # 新增：任务抢占 / 状态流转 / 重试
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
│       ├── browser_tools.py        # 浏览器工具（搜索 / 浏览 / 预览）
│       ├── shell_tools.py          # Shell / 版本管理 / 包安装工具
│       ├── code_tools.py           # Python / Node.js 代码执行工具
│       ├── file_tools.py           # 沙箱文件工具
│       └── attachment_tools.py     # COS/OSS 附件工具
├── worker/                         # 新增：后台任务 worker
│   ├── __init__.py
│   └── workflow_worker.py          # 入队信号唤醒后抢占 workflow_jobs 并执行 LangGraph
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
    └── postgres.py
```

---

## 7. 关键依赖包（新增）

在 `pyproject.toml` 中追加：

```toml
# Agent
"langgraph>=0.2.0"
"langchain-community>=0.3.0"

# Sandbox
"e2b-code-interpreter>=1.0.0"

# Object Storage
"cos-python-sdk-v5>=1.9.0"   # 腾讯 COS
"oss2>=2.18.0"                # 阿里 OSS

# Utilities
"python-multipart>=0.0.9"     # 文件上传
"aiofiles>=24.1.0"
```
