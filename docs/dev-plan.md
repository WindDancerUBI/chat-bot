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
Phase 5 │ SessionService + Worker │ 2天  │ 入队执行 + 后台 worker + SSE 订阅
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
  # event_data(JSONB) —— 持久化事件 JSON，供消息区域历史展示（不存 answer_chunk）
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
- 工具调用不要再冗余保存到 `messages`；消息区关键过程统一从 `message_events` 渲染，最终回答读取 `messages.content`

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

**目标**：围绕单条 assistant message 实现一次完整的 Plan → Execute → (Re-Plan) → Summarize 执行闭环，并把步骤栏、事件流、网站预览都接到当前的 `message_steps` / `message_events` / `sandbox_sessions` 架构上。

**参考**：[agent-workflow.md](./agent-workflow.md)

### 实施原则

- Phase 4 只负责“一次 message 执行”，不引入 LangGraph runtime checkpoint/resume
- 重试不是 Phase 4 的职责；Phase 5 会先清空旧的 `message_steps` / `message_events`，再把同一条 message 当第一次执行重新进入 Phase 4
- 所有关键节点和工具事件统一通过 `event_publisher` 写入 `message_events`，步骤栏状态统一同步到 `message_steps`；高频回答 chunk 不落库
- GUI、网站、数据看板、小游戏、管理后台等前端任务默认按 Web 交付，优先产出可预览结果
- 跨消息“记忆”来自 session 历史消息和沙箱快照恢复，而不是单独的 memory 模块

### 任务清单

#### 4.1 状态定义

- [ ] `app/agent/__init__.py`
- [ ] `app/agent/state.py` — 定义 `PlanStep`、`StepResult`、`AttachmentContext`、`AgentState`
  - 输入：`user_input`、`session_id`、`message_id`、`job_id`、`attachments`
  - 规划：`plan_steps`、`current_step_index`、`replan_count`
  - 上下文：`messages: Annotated[list, add_messages]`、`step_results: Annotated[list[dict], operator.add]`
  - 执行环境：`sandbox_id: str | None`
  - 状态：`message_status` 统一使用 `queued / planning / running / completed / failed / cancelled`
  - 输出：`preview_urls: list[str]`、`final_answer: str | None`
  - 发布器：`event_publisher`（唯一事件出口，负责写入 `message_events` 并同步更新 `message_steps` / `messages` / `workflow_jobs`）
  - 约束：不再保留 `worker_id`、`waiting_tool`、`error` 这类与当前消息状态模型不一致的字段

**注意事项**：

- `attachments` 必须是“解析后可直接给 LLM 使用”的上下文对象，而不是原始二进制
- `messages` 进入工作流前由 SessionService 注入 session 历史消息，用于跨消息延续上下文
- `preview_urls` 用于聚合本轮执行中产生的所有可访问预览地址，最终由总结节点和接口层返回

#### 4.2 LLM 构建器

- [ ] `app/agent/builder.py` — `LLMBuilder` 与模型能力封装
  - `build(llm_config: dict) -> ChatOpenAI`：统一构建普通对话模型
  - `build_structured(llm_config: dict, schema)`：供 plan/replan 节点做结构化输出
  - `get_llm_from_db(user_id, db)`：从用户配置读取并构建模型
  - `detect_capabilities(llm_config)`：至少区分是否支持多模态输入
  - `streaming=True` 仅用于未来需要实时 token 级输出且不落库的场景

**注意事项**：

- Plan/Re-Plan 节点优先使用结构化输出，避免手写 JSON 解析脆弱性
- 非多模态模型进入工作流前必须先走附件解析，不直接吃原始图片/PDF/表格二进制
- LLM 构建器不负责 session 历史加载；历史消息由 SessionService 注入 `AgentState.messages`

#### 4.3 工具集

- [ ] `app/agent/tools/__init__.py`
- [ ] `app/agent/tools/browser_tools.py` — 浏览器与网页预览工具集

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

**补充要求**：

- `tool_called` / `tool_result` 事件体至少包含 `tool_group`、`tool_name`、`step_index`、`status`
- `start_preview_server` 成功后除了写入 `message_events`，还要把 URL 累加到 `preview_urls`
- 网站应用类任务中，Node.js 相关工具必须支持 `npm install` / `pnpm install` / `npm run dev` / `npm run build` 这类标准流程

#### 4.3.1 非多模态 LLM 的附件解析方案

当使用 DeepSeek 这类非多模态模型时，不能直接把图片、PDF、表格二进制喂给 LLM，需要先做解析预处理：

- [ ] 增加 `AttachmentParser` 预处理链路，在进入 Plan Node 前完成附件解析
- [ ] 文本类附件（txt / md / json / csv / html）直接解码为文本，必要时截断并附带摘要
- [ ] 文档类附件（pdf / docx / xlsx）在沙箱中调用 Python 库提取正文、表头、样例行，再生成结构化摘要
- [ ] 图片类附件对非多模态 LLM 默认不直接送模；优先 OCR 提取文本，若无法 OCR，则仅提供元数据并提示能力限制
- [ ] 音视频类附件默认走转写链路；若没有转写能力，则提示用户切换多模态模型或提供文字描述
- [ ] 解析结果写入 `attachments[].content` / `attachments[].summary`，供 Plan/Execute 节点使用，而不是直接传原始二进制

#### 4.3.2 Web 应用任务默认执行路径

当用户目标是网站、网页应用、管理后台、数据看板、小游戏、落地页时，Phase 4 默认按“可运行 Web 产物”处理：

- [ ] Plan Node 识别任务类型并优先规划 Web 方案
- [ ] 若用户明确要求 `Next.js`，优先按 Next.js 执行；若明确要求 `React`，优先按 React/Vite 执行；仅简单静态页面才退化为 HTML/CSS/JS
- [ ] Execute Node 对这类任务的常见步骤要覆盖：准备 Node 运行时 → 初始化项目/写入文件 → 安装依赖 → 启动开发服务器或构建 → 获取预览 URL
- [ ] 如果 `npm install`、`pnpm install`、构建或预览启动失败，要以 `step_failed` 进入 replan，而不是静默跳过
- [ ] 总结节点要把预览地址、运行方式和关键产物文件明确写入最终回答

#### 4.4 Agent 节点

- [ ] `app/agent/nodes/__init__.py`
- [ ] `app/agent/nodes/plan_node.py` — Plan Agent 节点

  System Prompt / 节点职责：

  - 代码/游戏/GUI/网站类任务优先规划 Web 实现路径（HTML+JS / React / Next.js / Vite）
  - 步骤数控制在 3~8 个
  - 输出结构化步骤和整体摘要
  - 调用前推送 `thinking`，完成后推送 `plan_created`
  - `plan_created` 后覆盖写入 `message_steps`
  - 如果任务需要可视化交付，规划里必须包含“生成可预览结果”相关步骤
- [ ] `app/agent/nodes/execute_node.py` — ReAct 执行节点

  - 使用 LangGraph `create_react_agent` 构建带工具的执行 Agent
  - 注入 LangChain `CallbackHandler` 捕获 `tool_called` / `tool_result`
  - 执行开始推送 `step_started`，完成推送 `step_completed`，异常推送 `step_failed`
  - 每次步骤状态变化都同步刷新 `message_steps`
  - 当步骤涉及 Node.js / 网站运行时，必须显式准备运行时、安装依赖并启动预览，而不是只生成代码文本
- [ ] `app/agent/nodes/replan_node.py` — 重新规划节点

  - 基于失败步骤、最近的工具输出和错误摘要，只更新剩余步骤
  - 推送 `plan_updated` 事件，并重建未完成部分的 `message_steps`
  - 针对网站任务，replan 要能聚焦依赖安装失败、构建错误、预览服务未启动等常见问题
- [ ] `app/agent/nodes/summarize_node.py` — 总结节点

  - 生成最终答案，不逐 token 写入 `message_events`
  - 如果本轮存在 `preview_urls`，必须在答案中说明如何访问预览
  - 完成后推送 `completed` 事件，并返回 `final_answer`

#### 4.5 工作流组装

- [ ] `app/agent/workflow.py`
  - `route_step(state)` — 路由：还有步骤 → execute，否则 → summarize
  - `route_after_execute(state)` — 路由：失败→replan，完成→summarize，否则→execute
  - `build_workflow() → CompiledStateGraph` — 组装完整 StateGraph
  - 全局单例 `_workflow = None`，通过 `get_workflow()` 获取

**执行约束**：

- `replan_count < 3`，超过后直接进入总结节点，避免无限循环
- Phase 4 不负责清理重试残留；进入工作流前默认 `message_steps` / `message_events` 已经由 Phase 5 准备好
- 进入工作流时默认已经拿到 session 历史消息和沙箱恢复基线；Phase 4 只消费这些上下文，不负责决定重试清理策略

#### 4.6 Phase 4 验收点

- [ ] 普通问答任务可以稳定输出 `plan_created` → `step_completed` → `completed`
- [ ] 带附件任务在非多模态模型下可以先解析，再进入计划与执行
- [ ] 网站应用任务可以生成可运行产物，并返回至少一个可访问的 `preview_url`
- [ ] `plan_updated` 路径可覆盖构建失败、依赖安装失败、预览不可访问等常见错误
- [ ] 所有工具调用都只进入 `message_events`，步骤栏状态完全由 `message_steps` 驱动

---

## Phase 5：SessionService + Worker + SSE 订阅

**目标**：将“发消息”“后台执行”“重试清残留”“事件订阅”“网站预览回传”解耦，保证用户离开页面后工作流继续运行，同时让失败消息可以按同一条 message 从头重跑。

**参考**：[sse-events.md](./sse-events.md)，[api-design.md §4](./api-design.md)

### 任务清单

#### 5.1 SessionService

- [ ] `app/service/session_service.py` — `SessionService` 类

  ```
  create_message_job(session_id, user_id, message, attachment_ids)
    ├── 1. 校验用户 LLM 配置是否存在
    ├── 2. 若 session_id = "new"，先创建 session
    ├── 3. 查询当前 session 是否存在未完成 workflow_jobs（queued/running/retrying），存在则返回 HTTP 409
    ├── 4. 查询附件信息（attachment_ids → AttachmentModel 列表）
    ├── 5. 创建 user message + assistant 占位 message（status=queued）
    ├── 6. 创建 workflow_jobs 记录（status=queued）
    ├── 7. 更新 sessions.last_message_at，必要时生成默认标题
    ├── 8. 写入初始 queued 事件到 message_events
    └── 9. 返回 session_id / user_message_id / assistant_message_id / job_id

  publish_event(message_id, event, status)  # 新增方法
    ├── 1. 计算当前 message 的下一个 sequence（同一 message 只允许一个活跃 worker）
    ├── 2. INSERT INTO message_events (message_id, step_id, event_type, source, message_status, display_text, event_data, sequence)
    ├── 3. 按事件类型同步更新 message_steps（plan_created / plan_updated / step_*）
    ├── 4. UPDATE messages.status / current_step_index / total_steps / updated_at
    └── 5. 若为终态事件，更新 workflow_jobs.status / messages.finished_at / sessions.last_message_at

  retry_message(message_id, user_id)  # 新增方法
    ├── 1. 校验该 message 属于当前用户，且 role=assistant，status ∈ failed / cancelled
    ├── 2. 查询当前 session 是否存在未完成 workflow_jobs（queued/running/retrying），存在则返回 HTTP 409
    ├── 3. DELETE FROM message_steps WHERE message_id = ?
    ├── 4. DELETE FROM message_events WHERE message_id = ?
    ├── 5. DELETE FROM attachments WHERE message_id = ? AND source = 'sandbox'
    ├── 6. 重置 messages.content / status / current_step_index / total_steps / error_summary / started_at / finished_at
    ├── 7. 重置 workflow_jobs.status=queued，并清空 started_at / finished_at / error，必要时 attempt += 1
    ├── 8. 如上轮失败执行暴露过临时 preview，清理对应 session 预览注册状态
    └── 9. 重新写入 queued 事件，按第一次发送这条消息重新执行

  retry_message() 额外约束
    ├── 1. 不创建新的 assistant message，继续复用原 message_id
    ├── 2. 重试后 message_events.sequence 从 1 重新开始
    ├── 3. 只保留当前这一次执行轨迹，旧失败事件、旧步骤、旧沙箱产物全部丢弃
    ├── 4. 沙箱恢复基线取当前 session 最近一次成功保存的 snapshot，而不是失败执行留下的临时状态
    └── 5. 前端在 retry 接口返回 202 后，应清空本地旧事件缓存，并从 after_sequence=0 重新订阅
  ```

  依赖注入：`get_session_service(db, sandbox_manager, upload_service, ...)`

**注意事项**：

- SessionService 不负责执行 LangGraph，只负责 session/message/job/event 的事务边界
- `publish_event()` 是持久化事件的唯一写入口，禁止节点或工具绕过它直接写 `message_events`
- `retry_message()` 是“逻辑重置”，不是“断点恢复”；因此不会保留上轮失败过程的任何 message 级残留

#### 5.2 Workflow Worker

- [ ] `app/worker/workflow_worker.py`

  ```
  run_forever()
    ├── 1. 启动时执行一次恢复扫描，抢占已落库但未执行的 queued/retrying 任务
    ├── 2. 空闲时等待 SessionService 的入队唤醒信号，不按秒轮询数据库
    ├── 3. 被唤醒后 SELECT ... FOR UPDATE SKIP LOCKED 抢占 queued/retrying 任务
    ├── 4. 更新 workflow_jobs.status=running, started_at
    ├── 5. 加载附件、历史消息、沙箱状态
    │   └── 若为 retry，则仍按“新的一次执行”加载 session 历史，但不加载该 message 被清空前的旧步骤与旧事件
    ├── 6. 判断当前 LLM 是否多模态；若不是，则先执行附件解析链路
    ├── 7. 构建 AgentState（含 job_id / event_publisher），调用 workflow.ainvoke()
    ├── 8. 执行过程中持续刷新 updated_at
    ├── 9. 工作流结束后：
    │   ├── 保存沙箱快照（save_snapshot）
    │   ├── 将沙箱产物文件记录到 attachments 表
    │   ├── 推送 attachments_uploaded 事件
    │   ├── 更新 message 记录（content=final_answer, status=completed）
    │   ├── 若生成了网站或网页应用，确保 preview_url 已写入事件并可访问
    │   └── 更新 workflow_jobs.status = completed
    └── 10. 异常处理：区分可自动重试的基础设施错误与普通执行失败，推送 error 事件，更新任务状态为 failed 或 retrying
  ```

**注意事项**：

- Neon / Serverless PostgreSQL 环境禁止使用高频空闲轮询；默认使用“入队信号唤醒 + 启动恢复扫描”，`workflow_worker_idle_scan_interval=0` 表示空闲不扫描
- Worker 内部只负责当前一次执行；若是手动 retry，进入 worker 前旧残留已被 SessionService 清掉
- `retrying` 只用于基础设施层面的自动再试，例如短暂网络失败、对象存储临时异常、沙箱连接抖动；不用于用户主动重试
- 网站任务成功标准不只是“代码写完”，还包括依赖安装、服务启动和预览可访问

#### 5.3 Session 路由（SSE 订阅）

- [ ] `app/router/session_router.py`

  ```
  POST /api/sessions/new/messages                         # 自动创建会话 + 入队
  POST /api/sessions/{id}/messages                        # 向已有会话发消息并入队
  POST /api/sessions/{id}/messages/{msg_id}/cancel        # 终止 queued/planning/running 的 assistant message
  POST /api/sessions/{id}/messages/{msg_id}/retry         # 重试失败/取消的 assistant message
  GET  /api/sessions/{id}/messages/{msg_id}/events        # 历史事件回放接口
  GET  /api/sessions/{id}/messages/{msg_id}/events/stream # SSE 增量订阅
  ```

  核心实现：

  ```python
  async def event_generator(message_id, after_sequence):
      last_sequence = after_sequence
      while True:
          events = await session_service.list_events_since(message_id, last_sequence)
          for event in events:
              last_sequence = event["sequence"]
              yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
          if await session_service.is_message_terminal(message_id) and not events:
              break
          await asyncio.sleep(1)

  return StreamingResponse(event_generator(), media_type="text/event-stream", ...)
  ```

  **防重复请求**：发消息前查询当前会话是否存在 `queued/running/retrying` 的 `workflow_jobs`，存在则返回 HTTP 409。
- [ ] 在 `app/router/router.py` 中注册 `session_router`

**补充要求**：

- cancel 接口成功后，前端应立即将该 message 标记为 `cancelled`，并等待终态事件自然收尾
- retry 接口返回 202 后，前端必须丢弃该 message 的本地步骤栏和事件区缓存，重新走历史拉取 + SSE 订阅
- SSE 订阅端只感知最新一轮执行；因为 retry 会清理旧事件，所以前端不需要实现多轮 attempt 切换

#### 5.4 新增 Schema

- [ ] `app/schema/session_schema.py` 扩展：
  - `SendMessageSchema`（请求体：message, attachment_ids）
  - `SendMessageAcceptedSchema`（响应体：session_id, user_message_id, assistant_message_id, job_id, status, events_url, stream_url）
  - `CancelMessageResponseSchema`（响应体：session_id, assistant_message_id, status）
  - `RetryMessageAcceptedSchema`（响应体：session_id, assistant_message_id, job_id, status, events_url, stream_url）
  - `SessionSchema`（会话列表响应）
  - `MessageDetailSchema`（消息详情，含 plan_steps, attachments）
  - `MessageEventsResponseSchema`（消息区域事件时间线响应）

**补充要求**：

- `MessageDetailSchema.plan_steps` 必须由 `message_steps` 聚合生成，不从 `message_events` 回放重建
- `MessageDetailSchema.attachments` 仅返回当前这条 message 最新一轮执行留下的附件；retry 清理掉的旧沙箱产物不应再暴露
- 网站任务的 `MessageDetailSchema` 应能带出可用的 preview 信息（来自本轮事件或聚合字段）

---

## Phase 6：会话 & 消息 REST 接口

**目标**：实现 session 列表、消息历史、消息详情的稳定读取接口，并保证读取到的都是“当前有效执行视图”。

**参考**：[api-design.md §3](./api-design.md)

### 任务清单

#### 6.1 SessionService

- [X] `app/service/session_service.py`
  - `list_sessions(user_id)` → 按 `updated_at` 降序
  - `get_session(session_id, user_id)` → 含鉴权（只能看自己的）
  - `create_session(user_id, title)` → 创建空会话
  - `delete_session(session_id, user_id)` → 级联删除消息、附件

**补充要求**：

- `list_sessions()` 需要优先按 `last_message_at` / `updated_at` 排序
- session 列表是否展示“进行中”标记，应来自是否存在活动 `workflow_jobs`，而不是 session 表额外状态字段

#### 6.2 MessageService

- [X] `app/service/message_service.py`
  - `list_messages(session_id, user_id)` → 含附件、预览URL等完整信息
  - `get_message_detail(session_id, message_id, user_id)` → 返回当前 message 的 plan_steps / attachments / 可用预览信息
  - `list_message_events(session_id, message_id, user_id)` → 返回当前 message 最新一轮执行的持久化事件流

**补充要求**：

- 对于发生过 retry 的 message，MessageService 不需要返回历史 attempt；因为旧事件和旧步骤已经被删除
- `list_messages()` 必须聚合 `message_steps` 作为顶部步骤栏数据来源，而不是从 `message_events` 反推
- 如果 message 是网站任务，服务层应把本轮最新可访问预览信息一起带出，供前端直接展示“打开预览”入口

#### 6.3 路由整合

在 `app/router/session_router.py` 中补充：

```
GET    /api/sessions              # 会话列表
POST   /api/sessions              # 创建空会话
DELETE /api/sessions/{id}         # 删除会话（需确认）
GET    /api/sessions/{id}/messages # 消息历史
GET    /api/sessions/{id}/messages/{message_id} # 单条消息详情（可选，但推荐）
```

**验收点**：

- [X] session 列表能正确展示最近会话、进行中状态和标题
- [X] message 历史接口能稳定返回 plan_steps、附件、预览信息
- [X] retry 后同一条 message 在历史接口中只呈现最新一次执行视图，不再出现旧失败残留

---

## Phase 7：集成测试 & 调优

**目标**：验证“发消息 → 执行 → 预览 → 终止/重试 → 历史恢复”的完整闭环，并收敛前端网站生成场景的性能与稳定性。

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
uv add langgraph langchain-community oss2 python-multipart aiofiles pydantic-settings
```

当前状态：`pyproject.toml` 与 `uv.lock` 已同步 Phase 7 依赖。

#### 7.2 环境变量

在 `.env.dev` 中补充：

```env
# E2B
E2B_API_KEY=e2b_xxxx

# 对象存储
STORAGE_TYPE=cos
COS_SECRET_ID=AKIDxxxx
COS_SECRET_KEY=xxxx
COS_REGION=ap-shanghai
COS_BUCKET=chat-bot-files-xxxx
```

当前状态：`.env.dev` 已具备 E2B 与对象存储配置；实际密钥不写入文档。

#### 7.3 端到端测试场景

| 场景                            | 验证点                         |
| ------------------------------- | ------------------------------ |
| 用户发消息 → 收到 SSE 计划步骤 | plan_created 事件格式正确      |
| ReAct Agent 调用 search_web     | tool_called / tool_result 事件 |
| 沙箱写文件 + 读文件             | file_created 事件，内容一致    |
| Python HTTP Server 预览         | preview_url 事件，URL 可访问   |
| React/Vite 项目创建 + 预览      | npm/pnpm install → dev → 预览 URL |
| Next.js 项目创建 + 预览         | npm install → dev → 预览 URL |
| 用户发第二条消息（继续修改）    | 沙箱快照恢复，文件仍存在       |
| 上传 CSV → Agent 分析并绘图    | 附件读取 + Python 执行         |
| 用户关闭页面后重新登录          | 历史消息可见，events 可按 sequence 回放 |
| LLM 未配置时发消息              | HTTP 400 错误响应              |
| 工作流执行中重复发消息          | HTTP 409 冲突响应              |
| 失败消息点击重试                | 旧 steps/events/沙箱产物被清理，同一 message_id 从 sequence=1 重跑 |
| 网站任务重试                    | 旧 preview 不再显示，新一轮执行重新返回 preview_url |

当前自动化覆盖：

- `test/test_phase4_tools.py` 覆盖 `tool_called` / `tool_result`、`file_created`、`preview_url`、附件读取下载上传。
- `test/test_phase7_integration.py` 覆盖 LLM 未配置 400、活动 job 冲突 409、失败后 retry 清理旧事件并从 `sequence=1` 重跑、历史详情恢复最新 preview。
- 真实 E2B + 真实 LLM 的 React/Vite、Next.js、CSV 绘图慢速 E2E 尚未固化为默认测试，应作为带环境变量的手动/慢测试执行。

#### 7.4 Prompt 调优重点

- [X] Plan Node：补充 GUI 类任务强制 Web 化规则（贪吃蛇 / 计算器等）
- [X] Plan Node：React / Next.js / Vite 等重型框架任务步骤中明确标注“安装依赖（耗时约30秒）”
- [X] Execute Node：步骤失败时的错误摘要格式，使 replan_node 能精准定位问题
- [X] Summarize Node：有预览 URL 时，在最终答案中明确告知用户如何查看
- [X] Re-Plan Node：针对构建失败、端口未监听、依赖缺失、运行时版本错误给出可操作的修正步骤

#### 7.5 性能优化

- [X] `SandboxClient` 实例在同一次 `run_workflow` 中复用（不重复创建沙箱）
- [X] 快照打包时排除 `node_modules` 和 `__pycache__`：

  ```bash
  tar --exclude='*/node_modules' --exclude='*/__pycache__' \
      --exclude='*.pyc' -czf /tmp/snapshot.tar.gz -C /home/user .
  ```
- [X] SSE 订阅断开只结束当前连接，不取消后台 job；客户端重连时通过 `after_sequence` 续读事件
- [ ] 网站任务可考虑对常见脚手架启用模板缓存，减少 `npm install` / `pnpm install` 冷启动时间

#### 7.6 Phase 7 验收点

- [ ] 普通问答、附件分析、网站任务三类主路径都能完整跑通
- [ ] 用户终止后，同一条 message 可以重试，并看到全新的步骤栏和事件区
- [ ] Next.js 或 React/Vite 网站任务可以稳定返回可访问预览地址
- [X] 用户重新登录后，session 历史、最新消息视图和事件时间线都能恢复

---

## 模块依赖关系

```
Phase 1 (数据层)
    └─► Phase 2 (存储模块)
            └─► Phase 3 (沙箱模块，依赖存储做快照上传)
                    └─► Phase 4 (Agent 工作流，依赖沙箱工具)
                            └─► Phase 5 (SessionService + SSE，依赖工作流)
                                    └─► Phase 6 (会话接口，依赖 Phase 1 模型)
                                            └─► Phase 7 (测试调优)
```

Phase 2 和 Phase 3 可**并行开发**（相互独立，在 Phase 4 前完成即可）。

---

## 关键风险与应对

| 风险                        | 概率 | 应对                                                      |
| --------------------------- | ---- | --------------------------------------------------------- |
| E2B 沙箱启动慢（10~30s）    | 高   | 自定义模板预装依赖；在 SSE 推送 `thinking` 事件告知用户 |
| React / Next.js 安装依赖超时 | 中   | 自定义模板预缓存依赖；设置 E2B timeout ≥ 3600s；必要时优先 Vite |
| LLM 输出 Plan JSON 格式错误 | 中   | 使用 `with_structured_output` 或重试解析；最多重试3次   |
| SSE 连接中途断开            | 中   | 不取消后台任务；前端重连后按 `after_sequence` 补齐事件 |
| COS/OSS 上传失败            | 低   | 重试3次；失败不影响消息完成，仅记录错误日志               |
| 沙箱快照 tar.gz 过大        | 低   | 排除 node_modules；限制最大 500MB                         |
| 失败消息重试后仍残留旧产物  | 中   | retry_message 中强制清理旧 steps/events/沙箱附件，并重置预览状态 |
