# 开发计划文档

## 当前状态（已完成基础设施）

| 模块                       | 状态    | 说明                            |
| -------------------------- | ------- | ------------------------------- |
| FastAPI 框架 + 生命周期    | ✅ 完成 | `app/main.py`                 |
| PostgreSQL 连接            | ✅ 完成 | `app/lib/storage/`            |
| 统一异常处理 + 响应格式    | ✅ 完成 | `app/lib/handler/`            |
| 日志系统                   | ✅ 完成 | `app/lib/logger/`             |
| 用户注册 / 登录 / JWT 认证 | ✅ 完成 | `app/router/user_router.py`   |
| LLM 配置 CRUD              | ✅ 完成 | `app/router/config_router.py` |
| Agent 配置 CRUD            | ✅ 完成 | `app/router/config_router.py` |
| Alembic 迁移体系           | ✅ 完成 | `alembic/`                    |
| Settings 配置加载          | ✅ 完成 | `app/lib/config/settings.py`  |

---

## 开发阶段总览

```
Phase 1 │ 数据层扩展          │ 1~2天   │ 新增7张表 + Alembic 迁移
Phase 2 │ 对象存储模块        │ 1天     │ COS/OSS 抽象 + 工厂 + 文件上传接口
Phase 3 │ E2B 沙箱模块        │ 2天     │ 客户端封装 + 快照管理 + 自定义模板
Phase 4 │ LangGraph Agent 工作流 │ 3~4天 │ 状态定义 + 4个节点 + 工具集
Phase 5 │ ChatService + Worker │ 2天     │ 入队执行 + 后台 worker + SSE 订阅
Phase 6 │ 会话 & 消息接口     │ 1天     │ 会话列表/历史消息 REST 接口
Phase 7 │ 集成测试 & 调优     │ 2天     │ E2E 测试 + Prompt 调优 + 性能
```

---

## Phase 1：数据层扩展

**目标**：新增 `sessions`、`messages`、`message_steps`、`attachments`、`sandbox_sessions`、`message_events`、`workflow_jobs` 七张表。

**参考**：[architecture.md §5 数据库表设计](./architecture.md)

### 任务清单

#### 1.1 新增 SQLAlchemy Model

- [X] `app/model/session_model.py`

  ```python
  # 字段：id, user_id, title
  # last_message_at, created_at, updated_at
  ```
- [X] `app/model/message_model.py`

  ```python
  # 字段：id, session_id, reply_to_message_id, sequence
  # role(user/assistant/system), content(Text)
  # status(created/queued/planning/running/completed/failed/cancelled)
  # current_step_index, total_steps, error_summary
  # started_at, finished_at, created_at, updated_at
  ```
- [ ] `app/model/message_step_model.py`

  ```python
  # 字段：id, message_id, step_index
  # title, description, status(pending/running/completed/failed/skipped)
  # result_summary
  # started_at, completed_at, created_at, updated_at
  ```
- [X] `app/model/attachment_model.py`

  ```python
  # 字段：id, session_id, message_id(nullable)
  # file_name, file_size, mime_type
  # storage_url, storage_key
  # source(upload/sandbox)
  # created_at
  ```
- [X] `app/model/sandbox_session_model.py`

  ```python
  # 字段：id, session_id(unique)
  # sandbox_id(当前活跃sandbox)
  # snapshot_url, snapshot_key(最新快照)
  # preview_sandbox_id(正在预览的长驻sandbox)
  # preview_url, preview_expires_at
  # last_active_at, created_at, updated_at
  ```
- [X] `app/model/message_event_model.py`  **新增（方案 B）**

  ```python
  # 字段：id, message_id(FK, cascade delete)
  # step_id(nullable FK -> message_steps.id)
  # event_type(TEXT)  —— queued / thinking / agent_note / tool_called / tool_result / step_completed ...
  # source(TEXT)      —— planner / executor / tool / assistant / system
  # message_status(TEXT) —— queued / planning / running / completed / failed / cancelled
  # display_text(TEXT) —— 中间区域可直接展示的摘要
  # event_data(JSONB) —— 完整事件 JSON，供消息区域直接展示
  # sequence(BigInteger) —— 事件顺序，单调递增
  # created_at
  ```
- [ ] `app/model/workflow_job_model.py`

  ```python
  # 字段：id, session_id, message_id(unique)
  # status(queued/running/retrying/completed/failed/cancelled)
  # attempt, started_at, finished_at
  # error, created_at, updated_at
  ```
- [X] 在 `app/model/__init__.py` 中导出所有新 Model（含 `MessageEventModel`）

#### 1.2 生成 Alembic 迁移

```bash
# 生成迁移文件
uv run alembic revision --autogenerate -m "redesign_session_message_tables"

# 检查生成的迁移文件，确认无误后执行
uv run alembic upgrade head
```

**注意事项**：

- `sessions` 不再保存执行状态；执行状态属于 `messages` / `workflow_jobs`
- `messages` 是执行聚合根，一条 assistant message 对应自己的步骤和执行过程
- `message_steps` 是顶部步骤栏的真实数据来源；API 可按需聚合成 `plan_steps`
- `session_model.py` 中 `user_id` 需要 FK → `users.id`
- `attachment_model.py` 中 `message_id` 为可空 FK（沙箱快照不绑定消息）
- `message_event_model.py` 中 `message_id` 需要 `ON DELETE CASCADE`，确保消息删除后事件同步清除
- `message_event_model.py` 中 `step_id` 可空，用于把事件挂到某个 step 下
- `message_events` 需要唯一约束 `(message_id, sequence)`，避免并发写入时序冲突
- `workflow_job_model.py` 中 `message_id` 需要唯一约束，保证一条 assistant 消息只对应一个后台任务
- `workflow_jobs(session_id)` 需要部分唯一索引，保证同一会话同一时刻最多只有一条活动任务
- `workflow_jobs` 先只做后台任务状态表，不引入租约字段；异常中的任务可通过启动恢复或巡检任务重置为 `retrying`
- 同一条 assistant message 的“重试”不保留旧执行残留：先删除该 message 旧的 `message_steps` / `message_events`，再重置 `messages` / `workflow_jobs` 后从 `queued` 重新开始
- 工具调用不要再冗余保存到 `messages`；消息区统一从 `message_events` 渲染

---

## Phase 2：对象存储模块

**目标**：实现可切换的 COS/OSS 存储后端，提供文件上传 API 接口。

**参考**：[file-storage.md](./file-storage.md)

### 任务清单

#### 2.1 扩展 Settings 配置

在 `app/lib/config/settings.py` 中新增：

```python
# 对象存储
storage_backend: Literal["cos", "oss"] = "cos"

# 腾讯 COS
cos_secret_id: str = ""
cos_secret_key: str = ""
cos_region: str = "ap-shanghai"
cos_bucket: str = ""

# 阿里 OSS
oss_access_key_id: str = ""
oss_access_key_secret: str = ""
oss_endpoint: str = "oss-cn-shanghai.aliyuncs.com"
oss_bucket: str = ""
```

#### 2.2 新增存储模块

- [X] `app/storage/__init__.py` — 工厂函数 `get_storage_client()`
- [X] `app/storage/base.py` — `ObjectStorage` 抽象接口（upload/download/delete/presigned_url）
- [X] `app/storage/cos_storage.py` — 腾讯 COS 实现
- [X] `app/storage/oss_storage.py` — 阿里 OSS 实现

**注意事项**：

- COS/OSS SDK 均为同步库，需用 `asyncio.get_event_loop().run_in_executor(None, ...)` 包装为异步
- `upload()` 方法返回完整的公共访问 URL（公有读桶）
- 文件名必须通过 `_sanitize_filename()` 清理，防止路径穿越

#### 2.3 UploadService

- [X] `app/service/upload_service.py`
  - `upload_user_file()` — 用户上传附件
  - `upload_sandbox_output()` — 上传沙箱单个产物文件
  - `upload_sandbox_archive()` — 上传沙箱完整快照 tar.gz
  - 依赖注入函数 `get_upload_service()`

#### 2.4 上传路由

- [X] `app/router/upload_router.py`

  ```
  POST /api/upload?session_id=<uuid>
    - 支持多文件：Form 字段 files 可重复，每次最多 10 个
    - 限制：单文件最大 50MB
    - 校验：拒绝 .exe/.sh/.bat 等可执行文件
    - 返回：list[AttachmentUploadResponseSchema]

  GET /api/upload/{attachment_id}
    - 返回：附件详情 + 预签名下载 URL（有效期 1 小时）
  ```
- [X] 在 `app/router/router.py` 中注册 `upload_router`

#### 2.5 新增 Schema

- [X] `app/schema/attachment_schema.py`
  - `AttachmentSchema`（响应体）
  - `AttachmentUploadResponseSchema`

---

## Phase 3：E2B 沙箱模块

**目标**：封装 E2B 客户端，实现沙箱生命周期管理、快照持久化、预览 URL 支持。

**参考**：[sandbox-guide.md](./sandbox-guide.md)

### 任务清单

#### 3.1 扩展 Settings 配置

```python
# E2B
e2b_api_key: str = ""
e2b_sandbox_timeout: int = 3600       # 默认1小时
e2b_preview_max_keepalive: int = 7200 # 预览沙箱最长保活2小时
```

默认不依赖自定义模板；当任务明确要求 Python / Node.js 版本时，在沙箱内通过 `uv` / `nvm` 按需安装与切换。

#### 3.2 E2B 客户端封装

- [ ] `app/sandbox/__init__.py`
- [ ] `app/sandbox/e2b_client.py` — `SandboxClient` 类
  - `create()` — 创建新沙箱
  - `connect()` — 连接已有沙箱
  - `run_python(code)` — Jupyter 内核执行 Python
  - `run_shell(command, background=False)` — Shell 命令
  - `ensure_uv()` / `ensure_nvm()` — 检查运行时管理工具，不存在则自动安装
  - `use_python_version(version)` — 通过 `uv python install` / `uv venv` 切换 Python 版本
  - `use_node_version(version)` — 通过 `nvm install/use` 切换 Node.js 版本
  - `get_runtime_versions()` — 返回当前 Python / Node.js / npm / uv 版本信息
  - `write_file(path, content)` — 写入文件
  - `read_file(path)` — 读取文件
  - `list_files(directory)` — 列出目录
  - `start_preview_server(port, command)` — 启动服务并返回 HTTPS URL
  - `_wait_for_port(port, timeout)` — 等待服务就绪（轮询 HTTP）
  - `create_snapshot_archive()` — 打包 /home/user → tar.gz bytes
  - `restore_from_archive(archive_bytes)` — 解压恢复
  - `close()` — 关闭沙箱

#### 3.3 沙箱会话管理器

- [ ] `app/sandbox/snapshot.py` — `SandboxSessionManager` 类
  - `get_or_create_sandbox(session_id)` — 获取/创建/恢复沙箱
  - `save_snapshot(session_id, sandbox, message_id)` — 打包上传快照
  - `register_preview_sandbox(session_id, sandbox_id, url)` — 记录预览沙箱
  - `keepalive_preview_sandbox(session_id)` — 心跳续期
  - `list_sandbox_files(sandbox)` — 列出产物文件

#### 3.4 运行时版本切换策略（默认方案）

- [ ] 不默认依赖 `e2b.Dockerfile` 或自定义模板，优先保持基础沙箱可用
- [ ] 当用户要求 `Python 3.12`、`Node 20` 这类显式版本时：
  - 先检查沙箱中是否存在 `uv` / `nvm`
  - 若不存在，先安装对应工具
  - 若已存在，直接切换到目标版本
- [ ] 约定执行顺序：
  - Python 任务：`ensure_uv()` → `use_python_version(version)` → `install_python_packages()` / `run_python()`
  - Node.js 任务：`ensure_nvm()` → `use_node_version(version)` → `install_node_packages()` / `run_nodejs()`
- [ ] 仅在后续性能优化阶段，才考虑用自定义模板预装常用依赖

**注意事项**：

- E2B API Key 必须在 Settings 中配置，启动时检查非空
- 预览沙箱（`preview_sandbox_id`）与执行沙箱分开管理
- 快照打包命令需排除 `node_modules`（避免包过大）：`tar --exclude='*/node_modules' -czf ...`
- 当任务指定运行时版本时，必须先检查并准备 `uv` / `nvm`，再执行后续命令

---

## Phase 4：LangGraph Agent 工作流

**目标**：实现完整的 Plan → Execute → (Re-Plan) → Summarize 工作流，含所有工具。

**参考**：[agent-workflow.md](./agent-workflow.md)

### 任务清单

#### 4.1 状态定义

- [ ] `app/agent/__init__.py`
- [ ] `app/agent/state.py` — `AgentState` TypedDict
  - `user_input`, `session_id`, `message_id`, `attachments`
  - `plan_steps: list[PlanStep]`, `current_step_index`, `replan_count`
  - `messages: Annotated[list, add_messages]`
  - `step_results: Annotated[list, operator.add]`
  - `sandbox_id: str | None`
  - `message_status: str`（pending / running / waiting_tool / completed / error）
  - `preview_urls: list[str]`（累积所有预览URL）
  - `final_answer: str | None`
  - `job_id: str`（当前后台任务 ID）
  - `worker_id: str | None`（当前执行 worker 标识）
  - `event_publisher: object`（统一事件发布器，直接写入 `message_events`）

#### 4.2 LLM 构建器

- [ ] `app/agent/builder.py` — `LLMBuilder.build(llm_config: dict) → ChatOpenAI`
  - 统一用 `ChatOpenAI`（base_url 参数支持任意 OpenAI 兼容接口）
  - `streaming=True` 以支持流式输出
  - 提供 `get_llm_from_db(user_id, db)` 异步便捷函数

#### 4.3 工具集

- [ ] `app/agent/tools/__init__.py`
- [ ] `app/agent/tools/browser_tools.py` — 浏览器相关工具集

  | 工具                     | 说明 |
  | ------------------------ | ---- |
  | `search_web`            | 在沙箱 Playwright 浏览器中执行公开网页搜索 |
  | `browse_web`            | 打开目标网页并提取标题 / 正文 / 链接 |
  | `start_preview_server`  | 启动服务 + 返回预览 URL |

- [ ] `app/agent/tools/shell_tools.py` — Shell 与运行时管理工具集

  | 工具                        | 说明 |
  | --------------------------- | ---- |
  | `run_shell`               | 通用 Shell 命令 |
  | `ensure_uv`               | 检查 / 安装 uv |
  | `ensure_nvm`              | 检查 / 安装 nvm |
  | `use_python_version`      | 安装并切换 Python 版本 |
  | `use_node_version`        | 安装并切换 Node.js 版本 |
  | `get_runtime_versions`    | 查看当前运行时版本 |
  | `install_python_packages` | 安装 Python 依赖 |
  | `install_node_packages`   | 安装 Node.js 依赖 |

- [ ] `app/agent/tools/code_tools.py` — 代码执行工具集

  | 工具           | 说明 |
  | -------------- | ---- |
  | `run_python`  | Jupyter 内核执行 Python |
  | `run_nodejs`  | Shell 执行 node -e |

- [ ] `app/agent/tools/file_tools.py` — 沙箱文件工具集

  | 工具                   | 说明 |
  | ---------------------- | ---- |
  | `write_file`          | 写入文件到沙箱 |
  | `read_sandbox_file`   | 读取沙箱文件 |
  | `list_sandbox_files`  | 列出目录 |

- [ ] `app/agent/tools/attachment_tools.py` — 附件 / 对象存储工具集

  | 工具                              | 说明 |
  | --------------------------------- | ---- |
  | `read_attachment`                | 从 COS/OSS 读取用户上传附件内容 |
  | `download_attachment_to_sandbox` | 下载附件到沙箱工作目录 |
  | `upload_sandbox_file`            | 将沙箱产物上传到 COS/OSS |
  | `upload_sandbox_archive`         | 上传完整快照 tar.gz |

每个工具执行时都通过统一事件发布器推送 `tool_called` / `tool_result`；浏览器搜索不再依赖 Tavily，而是走沙箱内浏览器。

#### 4.3.1 非多模态 LLM 的附件解析方案

当使用 DeepSeek 这类非多模态模型时，不能直接把图片、PDF、表格二进制喂给 LLM，需要先做解析预处理：

- [ ] 增加 `AttachmentParser` 预处理链路，在进入 Plan Node 前完成附件解析
- [ ] 文本类附件（txt / md / json / csv / html）直接解码为文本，必要时截断并附带摘要
- [ ] 文档类附件（pdf / docx / xlsx）在沙箱中调用 Python 库提取正文、表头、样例行，再生成结构化摘要
- [ ] 图片类附件对非多模态 LLM 默认不直接送模；优先 OCR 提取文本，若无法 OCR，则仅提供元数据并提示能力限制
- [ ] 音视频类附件默认走转写链路；若没有转写能力，则提示用户切换多模态模型或提供文字描述
- [ ] 解析结果写入 `attachments[].content` / `attachments[].summary`，供 Plan/Execute 节点使用，而不是直接传原始二进制

#### 4.4 Agent 节点

- [ ] `app/agent/nodes/__init__.py`
- [ ] `app/agent/nodes/plan_node.py` — Plan Agent 节点

  System Prompt 关键规则：

  - 代码/游戏类任务优先规划 Web 实现路径（HTML+JS 或 Web 框架）
  - 步骤数 3~8 个
  - 输出严格 JSON：`{"steps": [...], "summary": "..."}`
  - 推送 `thinking` 事件（调用前）、`plan_created` 事件（完成后）
  - `plan_created` 后批量 upsert `message_steps`
- [ ] `app/agent/nodes/execute_node.py` — ReAct 执行节点

  - 使用 LangGraph `create_react_agent` 构建 ReAct Agent
  - 注入 LangChain `CallbackHandler` 捕获工具调用事件 → `event_publisher`
  - 执行失败时 `step.status = "failed"`，触发重新规划
  - 推送 `step_started` / `step_completed` / `step_failed` 事件
  - 每次步骤状态变化都同步更新 `message_steps`
- [ ] `app/agent/nodes/replan_node.py` — 重新规划节点

  - 基于已完成结果和失败原因，调用 LLM 更新剩余步骤
  - 推送 `plan_updated` 事件，并重建 `message_steps`
- [ ] `app/agent/nodes/summarize_node.py` — 总结节点

  - 流式生成最终答案，逐 token 推送 `answer_chunk` 事件
  - 完成后推送 `completed` 事件

#### 4.5 工作流组装

- [ ] `app/agent/workflow.py`
  - `route_step(state)` — 路由：还有步骤 → execute，否则 → summarize
  - `route_after_execute(state)` — 路由：失败→replan，完成→summarize，否则→execute
  - `build_workflow() → CompiledStateGraph` — 组装完整 StateGraph
  - 全局单例 `_workflow = None`，通过 `get_workflow()` 获取

---

## Phase 5：ChatService + Worker + SSE 订阅

**目标**：将“发消息”“后台执行”“事件订阅”解耦，保证用户离开页面后工作流继续运行。

**参考**：[sse-events.md](./sse-events.md)，[api-design.md §4](./api-design.md)

### 任务清单

#### 5.1 ChatService

- [ ] `app/service/chat_service.py` — `ChatService` 类

  ```
  create_message_job(session_id, user_id, message, attachment_ids)
    ├── 1. 校验用户 LLM 配置是否存在
    ├── 2. 查询当前会话是否存在未完成 workflow_jobs（queued/running/retrying），存在则返回 HTTP 409
    ├── 3. 查询附件信息（attachment_ids → AttachmentModel 列表）
    ├── 4. 创建 user message + assistant 占位 message（status=queued）
    ├── 5. 创建 workflow_jobs 记录（status=queued）
    ├── 6. 写入初始 queued 事件到 message_events
    └── 7. 返回 session_id / assistant_message_id / job_id

  publish_event(message_id, event, status)  # 新增方法
    ├── 1. 计算当前 message 的下一个 sequence（同一 message 只允许一个活跃 worker）
    ├── 2. INSERT INTO message_events (message_id, event_type, status, event_data, sequence)
    ├── 3. UPDATE messages.status / updated_at
    └── 4. 若为终态事件，更新 workflow_jobs.status 与 messages.finished_at

  retry_message(message_id, user_id)  # 新增方法
    ├── 1. 校验 message.status ∈ failed / cancelled
    ├── 2. DELETE FROM message_steps WHERE message_id = ?
    ├── 3. DELETE FROM message_events WHERE message_id = ?
    ├── 4. 重置 messages.content / status / step / error / started_at / finished_at
    ├── 5. 重置 workflow_jobs.status=queued，并清空 started_at / finished_at / error
    └── 6. 重新写入 queued 事件，按第一次发送这条消息重新执行

  retry_message() 额外约束
    ├── 1. 不创建新的 assistant message，继续复用原 message_id
    ├── 2. 重试后 message_events.sequence 从 1 重新开始
    ├── 3. 只保留当前这一次执行轨迹，旧失败事件与旧步骤全部丢弃
    └── 4. 沙箱恢复基线取当前 session 最近一次成功保存的 snapshot，而不是失败执行留下的临时状态
  ```

  依赖注入：`get_chat_service(db, sandbox_manager, upload_service, ...)`

#### 5.2 Workflow Worker

- [ ] `app/worker/workflow_worker.py`

  ```
  poll_and_run(worker_id)
    ├── 1. SELECT ... FOR UPDATE SKIP LOCKED 抢占 queued/retrying 任务
    ├── 2. 更新 workflow_jobs.status=running, started_at
    ├── 3. 加载附件、历史消息、沙箱状态
    │   └── 若为 retry，则仍按“新的一次执行”加载 session 历史，但不加载该 message 被清空前的旧步骤与旧事件
    ├── 4. 判断当前 LLM 是否多模态；若不是，则先执行附件解析链路
    ├── 5. 构建 AgentState（含 job_id / worker_id / event_publisher），调用 workflow.ainvoke()
    ├── 6. 执行过程中持续刷新 updated_at
    ├── 7. 工作流结束后：
    │   ├── 保存沙箱快照（save_snapshot）
    │   ├── 将沙箱产物文件记录到 attachments 表
    │   ├── 推送 attachments_uploaded 事件
    │   ├── 更新 message 记录（content=final_answer, status=completed）
    │   └── 更新 workflow_jobs.status = completed
    └── 8. 异常处理：推送 error 事件，更新任务状态为 failed 或 retrying
  ```

#### 5.3 Chat 路由（SSE 订阅）

- [ ] `app/router/chat_router.py`

  ```
  POST /api/sessions/new/messages                         # 自动创建会话 + 入队
  POST /api/sessions/{id}/messages                        # 向已有会话发消息并入队
  POST /api/sessions/{id}/messages/{msg_id}/retry         # 重试失败/取消的 assistant message
  GET  /api/sessions/{id}/messages/{msg_id}/events        # 历史事件回放接口
  GET  /api/sessions/{id}/messages/{msg_id}/events/stream # SSE 增量订阅
  ```

  核心实现：

  ```python
  async def event_generator(message_id, after_sequence):
      last_sequence = after_sequence
      while True:
          events = await chat_service.list_events_since(message_id, last_sequence)
          for event in events:
              last_sequence = event["sequence"]
              yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
          if await chat_service.is_message_terminal(message_id) and not events:
              break
          await asyncio.sleep(1)

  return StreamingResponse(event_generator(), media_type="text/event-stream", ...)
  ```

  **防重复请求**：发消息前查询当前会话是否存在 `queued/running/retrying` 的 `workflow_jobs`，存在则返回 HTTP 409。
- [ ] 在 `app/router/router.py` 中注册 `chat_router`

#### 5.4 新增 Schema

- [ ] `app/schema/chat_schema.py` 扩展：
  - `SendMessageSchema`（请求体：message, attachment_ids）
  - `SendMessageAcceptedSchema`（响应体：session_id, user_message_id, assistant_message_id, job_id）
  - `RetryMessageAcceptedSchema`（响应体：session_id, assistant_message_id, job_id）
  - `SessionSchema`（会话列表响应）
  - `MessageDetailSchema`（消息详情，含 plan_steps, attachments）
  - `MessageEventsResponseSchema`（消息区域事件时间线响应）

---

## Phase 6：会话 & 消息 REST 接口

**目标**：实现会话管理和消息历史查询接口。

**参考**：[api-design.md §3](./api-design.md)

### 任务清单

#### 6.1 SessionService

- [ ] `app/service/session_service.py`
  - `list_sessions(user_id)` → 按 `updated_at` 降序
  - `get_session(session_id, user_id)` → 含鉴权（只能看自己的）
  - `create_session(user_id, title)` → 创建空会话
  - `delete_session(session_id, user_id)` → 级联删除消息、附件

#### 6.2 MessageService

- [ ] `app/service/message_service.py`
  - `list_messages(session_id, user_id)` → 含附件、预览URL等完整信息

#### 6.3 路由整合

在 `app/router/chat_router.py` 中补充：

```
GET    /api/sessions              # 会话列表
POST   /api/sessions              # 创建空会话
DELETE /api/sessions/{id}         # 删除会话（需确认）
GET    /api/sessions/{id}/messages # 消息历史
```

---

## Phase 7：集成测试 & 调优

**目标**：验证完整链路，优化 Prompt 和性能。

### 任务清单

#### 7.1 依赖安装

更新 `pyproject.toml`，新增：

```toml
dependencies = [
    # 已有 ...
    "langgraph>=0.2.0",
    "langchain-community>=0.3.0",
    "e2b-code-interpreter>=1.0.0",
    "cos-python-sdk-v5>=1.9.0",
    "oss2>=2.18.0",
    "python-multipart>=0.0.9",
    "aiofiles>=24.1.0",
    "pydantic-settings>=2.0.0",
]
```

```bash
uv add langgraph langchain-community \
       e2b-code-interpreter cos-python-sdk-v5 oss2 \
       python-multipart aiofiles
```

#### 7.2 环境变量

在 `.env.dev` 中补充：

```env
# E2B
E2B_API_KEY=e2b_xxxx

# 对象存储
STORAGE_BACKEND=cos
COS_SECRET_ID=AKIDxxxx
COS_SECRET_KEY=xxxx
COS_REGION=ap-shanghai
COS_BUCKET=chat-bot-files-xxxx
```

#### 7.3 端到端测试场景

| 场景                            | 验证点                         |
| ------------------------------- | ------------------------------ |
| 用户发消息 → 收到 SSE 计划步骤 | plan_created 事件格式正确      |
| ReAct Agent 调用 search_web     | tool_called / tool_result 事件 |
| 沙箱写文件 + 读文件             | file_created 事件，内容一致    |
| Python HTTP Server 预览         | preview_url 事件，URL 可访问   |
| Next.js 项目创建 + 预览         | npm install → dev → 预览 URL |
| 用户发第二条消息（继续修改）    | 沙箱快照恢复，文件仍存在       |
| 上传 CSV → Agent 分析并绘图    | 附件读取 + Python 执行         |
| 用户关闭页面后重新登录          | 历史消息可见，events 可按 sequence 回放 |
| LLM 未配置时发消息              | HTTP 400 错误响应              |
| 工作流执行中重复发消息          | HTTP 409 冲突响应              |

#### 7.4 Prompt 调优重点

- [ ] Plan Node：补充 GUI 类任务强制 Web 化规则（贪吃蛇 / 计算器等）
- [ ] Plan Node：Next.js 等重型框架任务步骤中明确标注"安装依赖（耗时约30秒）"
- [ ] Execute Node：步骤失败时的错误摘要格式，使 replan_node 能精准定位问题
- [ ] Summarize Node：有预览 URL 时，在最终答案中明确告知用户如何查看

#### 7.5 性能优化

- [ ] `SandboxClient` 实例在同一次 `run_workflow` 中复用（不重复创建沙箱）
- [ ] 快照打包时排除 `node_modules` 和 `__pycache__`：

  ```bash
  tar --exclude='*/node_modules' --exclude='*/__pycache__' \
      --exclude='*.pyc' -czf /tmp/snapshot.tar.gz -C /home/user .
  ```
- [ ] SSE 订阅断开只结束当前连接，不取消后台 job；客户端重连时通过 `after_sequence` 续读事件

---

## 模块依赖关系

```
Phase 1 (数据层)
    └─► Phase 2 (存储模块)
            └─► Phase 3 (沙箱模块，依赖存储做快照上传)
                    └─► Phase 4 (Agent 工作流，依赖沙箱工具)
                            └─► Phase 5 (ChatService + SSE，依赖工作流)
                                    └─► Phase 6 (会话接口，依赖 Phase 1 模型)
                                            └─► Phase 7 (测试调优)
```

Phase 2 和 Phase 3 可**并行开发**（相互独立，在 Phase 4 前完成即可）。

---

## 关键风险与应对

| 风险                        | 概率 | 应对                                                      |
| --------------------------- | ---- | --------------------------------------------------------- |
| E2B 沙箱启动慢（10~30s）    | 高   | 自定义模板预装依赖；在 SSE 推送 `thinking` 事件告知用户 |
| Next.js npm install 超时    | 中   | 自定义模板预缓存 node_modules；设置 E2B timeout ≥ 3600s  |
| LLM 输出 Plan JSON 格式错误 | 中   | 使用 `with_structured_output` 或重试解析；最多重试3次   |
| SSE 连接中途断开            | 中   | 不取消后台任务；前端重连后按 `after_sequence` 补齐事件 |
| COS/OSS 上传失败            | 低   | 重试3次；失败不影响消息完成，仅记录错误日志               |
| 沙箱快照 tar.gz 过大        | 低   | 排除 node_modules；限制最大 500MB                         |
