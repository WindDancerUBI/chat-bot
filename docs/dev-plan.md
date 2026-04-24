# 开发计划文档

## 当前状态（已完成基础设施）

| 模块                       | 状态    | 说明                            |
| -------------------------- | ------- | ------------------------------- |
| FastAPI 框架 + 生命周期    | ✅ 完成 | `app/main.py`                 |
| PostgreSQL + Redis 连接    | ✅ 完成 | `app/lib/storage/`            |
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
Phase 1 │ 数据层扩展          │ 1~2天   │ 新增4张表 + Alembic 迁移
Phase 2 │ 对象存储模块        │ 1天     │ COS/OSS 抽象 + 工厂 + 文件上传接口
Phase 3 │ E2B 沙箱模块        │ 2天     │ 客户端封装 + 快照管理 + 自定义模板
Phase 4 │ LangGraph Agent 工作流 │ 3~4天 │ 状态定义 + 4个节点 + 工具集
Phase 5 │ ChatService + SSE   │ 2天     │ 工作流调度 + SSE 事件流路由
Phase 6 │ 会话 & 消息接口     │ 1天     │ 会话列表/历史消息 REST 接口
Phase 7 │ 集成测试 & 调优     │ 2天     │ E2E 测试 + Prompt 调优 + 性能
```

---

## Phase 1：数据层扩展

**目标**：新增 `conversations`、`messages`、`attachments`、`sandbox_sessions` 四张表。

**参考**：[architecture.md §5 数据库表设计](./architecture.md)

### 任务清单

#### 1.1 新增 SQLAlchemy Model

- [X] `app/model/conversation_model.py`

  ```python
  # 字段：id, user_id, title, status(idle/running/completed/error)
  # created_at, updated_at
  ```
- [X] `app/model/message_model.py`

  ```python
  # 字段：id, conversation_id, role(user/assistant), content(Text)
  # plan_steps(JSONB), tool_calls(JSONB)
  # status(pending/running/completed/error)
  # preview_urls(JSONB, 存储本次执行产生的预览URL列表)
  # created_at, updated_at
  ```
- [X] `app/model/attachment_model.py`

  ```python
  # 字段：id, conversation_id, message_id(nullable)
  # file_name, file_size, mime_type
  # storage_url, storage_key
  # source(upload/sandbox)
  # created_at
  ```
- [X] `app/model/sandbox_session_model.py`

  ```python
  # 字段：id, conversation_id(unique)
  # sandbox_id(当前活跃sandbox)
  # snapshot_url, snapshot_key(最新快照)
  # preview_sandbox_id(正在预览的长驻sandbox)
  # preview_url, preview_expires_at
  # last_active_at, created_at, updated_at
  ```
- [X] `app/model/message_event_model.py`  **新增（方案 B）**

  ```python
  # 字段：id, message_id(FK, cascade delete)
  # event_type(TEXT)  —— plan_created / tool_called / step_completed ...
  # event_data(JSONB) —— 完整事件 JSON，与 SSE 推送内容一致
  # sequence(Integer) —— 事件顺序，单调递增
  # created_at
  ```
- [X] 在 `app/model/__init__.py` 中导出所有新 Model（含 `MessageEventModel`）

#### 1.2 生成 Alembic 迁移

```bash
# 生成迁移文件
uv run alembic revision --autogenerate -m "add_conversations_messages_attachments_sandbox_events"

# 检查生成的迁移文件，确认无误后执行
uv run alembic upgrade head
```

**注意事项**：

- `message_model.py` 中 `plan_steps` / `tool_calls` 用 `JSONB` 类型
- `conversation_model.py` 中 `user_id` 需要 FK → `users.id`
- `attachment_model.py` 中 `message_id` 为可空 FK（沙箱快照不绑定消息）
- `message_event_model.py` 中 `message_id` 需要 `ON DELETE CASCADE`，确保消息删除后事件同步清除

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

- [ ] `app/storage/__init__.py` — 工厂函数 `get_storage_client()`
- [ ] `app/storage/base.py` — `ObjectStorage` 抽象接口（upload/download/delete/presigned_url）
- [ ] `app/storage/cos_storage.py` — 腾讯 COS 实现
- [ ] `app/storage/oss_storage.py` — 阿里 OSS 实现

**注意事项**：

- COS/OSS SDK 均为同步库，需用 `asyncio.get_event_loop().run_in_executor(None, ...)` 包装为异步
- `upload()` 方法返回完整的公共访问 URL（公有读桶）
- 文件名必须通过 `_sanitize_filename()` 清理，防止路径穿越

#### 2.3 UploadService

- [ ] `app/service/upload_service.py`
  - `upload_user_file()` — 用户上传附件
  - `upload_sandbox_output()` — 上传沙箱单个产物文件
  - `upload_sandbox_archive()` — 上传沙箱完整快照 tar.gz
  - 依赖注入函数 `get_upload_service()`

#### 2.4 上传路由

- [ ] `app/router/upload_router.py`

  ```
  POST /api/upload?conversation_id=<uuid>
    - 支持多文件：Form 字段 files 可重复，每次最多 10 个
    - 限制：单文件最大 50MB
    - 校验：拒绝 .exe/.sh/.bat 等可执行文件
    - 返回：list[AttachmentUploadResponseSchema]

  GET /api/upload/{attachment_id}
    - 返回：附件详情 + 预签名下载 URL（有效期 1 小时）
  ```
- [ ] 在 `app/router/router.py` 中注册 `upload_router`

#### 2.5 新增 Schema

- [ ] `app/schema/attachment_schema.py`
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
e2b_template_id: str = "base"         # 自定义模板ID，默认用base
```

#### 3.2 E2B 客户端封装

- [ ] `app/sandbox/__init__.py`
- [ ] `app/sandbox/e2b_client.py` — `SandboxClient` 类
  - `create()` — 创建新沙箱
  - `connect()` — 连接已有沙箱
  - `run_python(code)` — Jupyter 内核执行 Python
  - `run_shell(command, background=False)` — Shell 命令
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
  - `get_or_create_sandbox(conversation_id)` — 获取/创建/恢复沙箱
  - `save_snapshot(conversation_id, sandbox, message_id)` — 打包上传快照
  - `register_preview_sandbox(conversation_id, sandbox_id, url)` — 记录预览沙箱
  - `keepalive_preview_sandbox(conversation_id)` — 心跳续期
  - `list_sandbox_files(sandbox)` — 列出产物文件

#### 3.4 自定义 E2B 模板（可选，暂时不用）

- [ ] 在项目根目录创建 `e2b.Dockerfile`：

  ```dockerfile
  FROM e2bdev/code-interpreter:latest

  SHELL ["/bin/bash", "-lc"]

  ENV NVM_DIR=/usr/local/nvm
  ENV UV_INSTALL_DIR=/opt/uv

  # Install uv for Python tooling and version management.
  RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$UV_INSTALL_DIR" UV_NO_MODIFY_PATH=1 sh \
      && ln -sf "$UV_INSTALL_DIR/uv" /usr/local/bin/uv \
      && ln -sf "$UV_INSTALL_DIR/uvx" /usr/local/bin/uvx

  # Install nvm and set Node.js 18 as the default runtime with pnpm preinstalled.
  RUN mkdir -p "$NVM_DIR" \
      && curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | PROFILE=/dev/null NVM_DIR="$NVM_DIR" bash \
      && source "$NVM_DIR/nvm.sh" \
      && nvm install 18 \
      && nvm alias default 18 \
      && nvm use 18 \
      && npm install -g pnpm

  # Load nvm automatically in login shells used by E2B commands.
  RUN cat > /etc/profile.d/sandbox-runtime.sh <<'EOF'
  export NVM_DIR=/usr/local/nvm
  [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
  EOF

  # Preinstall common Python packages used by agent tasks.
  RUN pip install pandas numpy matplotlib seaborn requests beautifulsoup4 pillow

  # Warm a reusable Next.js template and dependency cache.
  WORKDIR /template
  RUN source "$NVM_DIR/nvm.sh" \
      && nvm use 18 \
      && npx create-next-app@latest . --typescript --tailwind --eslint \
          --app --src-dir --import-alias "@/*" --yes \
      && npm install
  ```
- [ ] 执行 `e2b template build` 注册模板，记录 template ID 到 `.env`

**注意事项**：

- E2B API Key 必须在 Settings 中配置，启动时检查非空
- 预览沙箱（`preview_sandbox_id`）与执行沙箱分开管理
- 快照打包命令需排除 `node_modules`（避免包过大）：`tar --exclude='*/node_modules' -czf ...`

---

## Phase 4：LangGraph Agent 工作流

**目标**：实现完整的 Plan → Execute → (Re-Plan) → Summarize 工作流，含所有工具。

**参考**：[agent-workflow.md](./agent-workflow.md)

### 任务清单

#### 4.1 状态定义

- [ ] `app/agent/__init__.py`
- [ ] `app/agent/state.py` — `AgentState` TypedDict
  - `user_input`, `conversation_id`, `message_id`, `attachments`
  - `plan_steps: list[PlanStep]`, `current_step_index`, `replan_count`
  - `messages: Annotated[list, add_messages]`
  - `step_results: Annotated[list, operator.add]`
  - `sandbox_id: str | None`
  - `preview_urls: list[str]`（累积所有预览URL）
  - `final_answer: str | None`
  - `event_queue: object`（asyncio.Queue）

#### 4.2 LLM 构建器

- [ ] `app/agent/builder.py` — `LLMBuilder.build(llm_config: dict) → ChatOpenAI`
  - 统一用 `ChatOpenAI`（base_url 参数支持任意 OpenAI 兼容接口）
  - `streaming=True` 以支持流式输出
  - 提供 `get_llm_from_db(user_id, db)` 异步便捷函数

#### 4.3 工具集

- [ ] `app/agent/tools/__init__.py`
- [ ] `app/agent/tools/sandbox_tools.py` — 沙箱工具集

  | 工具                        | 说明                    |
  | --------------------------- | ----------------------- |
  | `run_python`              | Jupyter 内核执行 Python |
  | `run_nodejs`              | Shell 执行 node -e      |
  | `run_shell`               | 通用 Shell 命令         |
  | `write_file`              | 写入文件到沙箱          |
  | `read_sandbox_file`       | 读取沙箱文件            |
  | `list_sandbox_files`      | 列出目录                |
  | `start_preview_server`    | 启动服务 + 返回预览 URL |
  | `install_python_packages` | `pip install`         |
  | `install_node_packages`   | `npm install`         |

  每个工具执行时通过 `event_queue` 推送 `tool_called` / `tool_result` 事件。
- [ ] `app/agent/tools/search_tools.py`

  - `search_web` — Tavily API 搜索
  - Settings 新增 `tavily_api_key: str = ""`
- [ ] `app/agent/tools/file_tools.py`

  - `read_attachment` — 从 COS/OSS 读取用户上传的附件内容

#### 4.4 Agent 节点

- [ ] `app/agent/nodes/__init__.py`
- [ ] `app/agent/nodes/plan_node.py` — Plan Agent 节点

  System Prompt 关键规则：

  - 代码/游戏类任务优先规划 Web 实现路径（HTML+JS 或 Web 框架）
  - 步骤数 3~8 个
  - 输出严格 JSON：`{"steps": [...], "summary": "..."}`
  - 推送 `thinking` 事件（调用前）、`plan_created` 事件（完成后）
- [ ] `app/agent/nodes/execute_node.py` — ReAct 执行节点

  - 使用 LangGraph `create_react_agent` 构建 ReAct Agent
  - 注入 LangChain `CallbackHandler` 捕获工具调用事件 → `event_queue`
  - 执行失败时 `step.status = "failed"`，触发重新规划
  - 推送 `step_started` / `step_completed` / `step_failed` 事件
- [ ] `app/agent/nodes/replan_node.py` — 重新规划节点

  - 基于已完成结果和失败原因，调用 LLM 更新剩余步骤
  - 推送 `plan_updated` 事件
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

## Phase 5：ChatService + SSE 路由

**目标**：将工作流与 HTTP 层连接，实现 SSE 实时事件流。

**参考**：[sse-events.md](./sse-events.md)，[api-design.md §4](./api-design.md)

### 任务清单

#### 5.1 ChatService

- [ ] `app/service/chat_service.py` — `ChatService` 类

  ```
  run_workflow(conversation_id, user_id, message, attachment_ids, event_queue)
    ├── 1. 校验用户 LLM 配置是否存在
    ├── 2. Redis SETNX 加会话运行锁（高效防重入）
    ├── 3. 查询附件信息（attachment_ids → AttachmentModel 列表）
    ├── 4. 更新 conversation.status = "running"
    ├── 5. 创建 message 记录（role=user + 新 assistant 消息占位）
    ├── 6. 获取/恢复沙箱（SandboxSessionManager.get_or_create_sandbox）
    ├── 7. 加载历史消息（用于跨消息上下文）
    ├── 8. 构建 AgentState，调用 workflow.ainvoke()
    ├── 9. 工作流结束后：
    │   ├── 保存沙箱快照（save_snapshot）
    │   ├── 将沙箱产物文件记录到 attachments 表
    │   ├── 推送 attachments_uploaded 事件
    │   ├── 更新 message 记录（content=final_answer, status=completed）
    │   └── 更新 conversation.status = "completed"
    ├── 10. 异常处理：推送 error 事件，更新状态为 "error"
    └── 11. finally：释放 Redis 会话运行锁

  persist_event(message_id, event, sequence)  # 新增方法
    ├── INSERT INTO message_events (message_id, event_type, event_data, sequence)
    └── LPUSH message:{message_id}:events <event_json>
          LTRIM message:{message_id}:events 0 199  (保留最近 200 条)
  ```

  依赖注入：`get_chat_service(db, sandbox_manager, upload_service, redis_client, ...)`

#### 5.2 Chat 路由（SSE）

- [ ] `app/router/chat_router.py`

  ```
  POST /api/conversations/new/messages       # 自动创建会话 + 发消息
  POST /api/conversations/{id}/messages      # 向已有会话发消息
  GET  /api/conversations/{id}/messages/{msg_id}/events  # 历史事件回放接口
  ```

  核心实现：

  ```python
  async def event_generator():
      queue = asyncio.Queue()
      # 后台运行工作流
      task = asyncio.create_task(chat_service.run_workflow(..., event_queue=queue))
      # 从 queue 取事件 → SSE 格式输出 + 异步持久化
      sequence = 0
      while True:
          event = await asyncio.wait_for(queue.get(), timeout=120)
          sequence += 1
          asyncio.create_task(chat_service.persist_event(message_id, event, sequence))
          yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
          if event["type"] in ("completed", "error"):
              break

  return StreamingResponse(event_generator(), media_type="text/event-stream", ...)
  ```

  **防重复请求**：发消息前执行 `Redis SETNX conversation:{id}:lock`，已加锁则返回 HTTP 409。
- [ ] 在 `app/router/router.py` 中注册 `chat_router`

#### 5.3 新增 Schema

- [ ] `app/schema/chat_schema.py` 扩展：
  - `SendMessageSchema`（请求体：message, attachment_ids）
  - `ConversationSchema`（会话列表响应）
  - `MessageDetailSchema`（消息详情，含 plan_steps, tool_calls, attachments）

---

## Phase 6：会话 & 消息 REST 接口

**目标**：实现会话管理和消息历史查询接口。

**参考**：[api-design.md §3](./api-design.md)

### 任务清单

#### 6.1 ConversationService

- [ ] `app/service/conversation_service.py`
  - `list_conversations(user_id)` → 按 `updated_at` 降序
  - `get_conversation(conversation_id, user_id)` → 含鉴权（只能看自己的）
  - `create_conversation(user_id, title)` → 创建空会话
  - `delete_conversation(conversation_id, user_id)` → 级联删除消息、附件

#### 6.2 MessageService

- [ ] `app/service/message_service.py`
  - `list_messages(conversation_id, user_id)` → 含附件、预览URL等完整信息

#### 6.3 路由整合

在 `app/router/chat_router.py` 中补充：

```
GET    /api/conversations              # 会话列表
POST   /api/conversations              # 创建空会话
DELETE /api/conversations/{id}         # 删除会话（需确认）
GET    /api/conversations/{id}/messages # 消息历史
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
    "tavily-python>=0.5.0",
    "e2b-code-interpreter>=1.0.0",
    "cos-python-sdk-v5>=1.9.0",
    "oss2>=2.18.0",
    "python-multipart>=0.0.9",
    "aiofiles>=24.1.0",
    "pydantic-settings>=2.0.0",
]
```

```bash
uv add langgraph langchain-community tavily-python \
       e2b-code-interpreter cos-python-sdk-v5 oss2 \
       python-multipart aiofiles
```

#### 7.2 环境变量

在 `.env.dev` 中补充：

```env
# E2B
E2B_API_KEY=e2b_xxxx
E2B_TEMPLATE_ID=base

# 对象存储
STORAGE_BACKEND=cos
COS_SECRET_ID=AKIDxxxx
COS_SECRET_KEY=xxxx
COS_REGION=ap-shanghai
COS_BUCKET=chat-bot-files-xxxx

# Tavily 搜索
TAVILY_API_KEY=tvly-xxxx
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
- [ ] SSE 连接断开检测：客户端断开时，通过 `request.is_disconnected()` 取消后台工作流 Task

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
| SSE 连接中途断开            | 中   | 前端断开时取消 Task；工作流结果写入 DB，可查消息历史恢复  |
| COS/OSS 上传失败            | 低   | 重试3次；失败不影响消息完成，仅记录错误日志               |
| 沙箱快照 tar.gz 过大        | 低   | 排除 node_modules；限制最大 500MB                         |
