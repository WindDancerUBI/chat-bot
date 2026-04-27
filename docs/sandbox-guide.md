# 沙箱方案设计文档

## 1. 选型分析

### 候选方案对比

| 方案 | 类型 | Python | JS/TS | Shell | 文件系统 | 浏览器预览 | 网络预览URL | 部署复杂度 | 成本 |
|------|------|--------|-------|-------|---------|-----------|-----------|-----------|------|
| **E2B** | 云托管 | ✅ | ✅ | ✅ | ✅ | ✅(Playwright) | ✅(内置隧道) | 极低 | 按量计费 |
| Docker | 自托管 | ✅ | ✅ | ✅ | ✅ | ⚠️(需额外配置) | ⚠️(需 ngrok) | 中等 | 服务器费用 |
| Daytona | 云托管 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 低 | 按量计费 |
| Modal | 云托管 | ✅ | ⚠️ | ✅ | ⚠️ | ❌ | ❌ | 低 | 按量计费 |
| Pyodide | 客户端 | ✅ | ❌ | ❌ | ⚠️ | ❌ | ❌ | 无 | 免费 |

### 推荐方案：**E2B（e2b.dev）**

**推荐理由**：
1. **开箱即用**：提供 Python SDK `e2b-code-interpreter`，几行代码即可创建沙箱
2. **原生预览 URL**：`sandbox.get_host(port)` 可直接获取外网可访问的预览 URL（HTTPS），无需额外配置
3. **持久化支持**：沙箱可暂停/恢复（Pause/Resume），支持跨消息持久状态
4. **工具齐全**：内置文件系统操作、Shell、Jupyter 内核、Playwright 浏览器
5. **安全隔离**：MicroVM 级别隔离，每个会话独立沙箱
6. **异步原生**：完整异步 SDK，与 FastAPI 完美集成

---

## 2. E2B 核心能力说明

### 2.1 沙箱生命周期

```
创建沙箱 → 执行代码/命令 → [暂停] → [恢复] → 关闭沙箱
   ↓
sandbox_id（字符串）用于标识，存入数据库
```

- 默认超时：5 分钟无操作自动关闭
- 可设置 `timeout` 延长至最长 24 小时
- **Pause/Resume**：可将沙箱状态序列化保存，之后恢复（商业版功能）
  - 免费版替代方案：将沙箱内文件打包上传 COS/OSS，新沙箱恢复时下载解压

### 2.2 支持的运行环境

- **Python**：通过 Jupyter 内核或直接 Shell 执行
- **Node.js**：通过 Shell `node script.js` 执行
- **Shell**：任意 bash 命令
- **包安装**：`pip install xxx` / `npm install xxx`
- **运行时版本管理**：通过 `uv` / `nvm` 动态安装并切换 Python / Node.js 版本
- **Web 服务预览**：启动 HTTP 服务后，通过 `sandbox.get_host(3000)` 获取预览 URL
- **浏览器搜索与网页访问**：通过 Playwright 在沙箱浏览器中执行公开网页搜索与页面抓取

### 2.3 运行时版本管理策略

默认不依赖自定义 E2B 模板预装运行时管理工具，而是在任务执行阶段按需检查与准备：

1. Python 版本要求：先 `ensure_uv()`，再 `use_python_version(version)`
2. Node.js 版本要求：先 `ensure_nvm()`，再 `use_node_version(version)`
3. 若工具不存在，则自动安装；若已存在，则直接切换版本
4. 版本切换结果通过 `tool_result` 事件回传，供前端展示

---

## 3. E2B 客户端封装

```python
# app/sandbox/e2b_client.py

from e2b_code_interpreter import AsyncSandbox
from typing import AsyncGenerator
import asyncio

class SandboxClient:
    """E2B 沙箱客户端，与一个 session 绑定"""

    def __init__(self, sandbox: AsyncSandbox):
        self._sandbox = sandbox

    @classmethod
    async def create(cls, timeout: int = 3600) -> "SandboxClient":
        """创建新沙箱"""
        sandbox = await AsyncSandbox.create(timeout=timeout)
        return cls(sandbox)

    @classmethod
    async def connect(cls, sandbox_id: str) -> "SandboxClient":
        """连接到已有沙箱（同一消息内复用）"""
        sandbox = await AsyncSandbox.connect(sandbox_id)
        return cls(sandbox)

    @property
    def sandbox_id(self) -> str:
        return self._sandbox.sandbox_id

    # ── 代码执行 ────────────────────────────────────────────────

    async def run_python(
        self,
        code: str,
        on_stdout=None,
        on_stderr=None,
    ) -> dict:
        """
        执行 Python 代码（Jupyter 内核）
        返回：{stdout, stderr, error, results}
        results 包含 rich output（图片、HTML 等）
        """
        execution = await self._sandbox.run_code(code)
        return {
            "stdout": execution.logs.stdout,
            "stderr": execution.logs.stderr,
            "error": execution.error.value if execution.error else None,
            "results": [r.data for r in execution.results],  # 图表、表格等
        }

    async def run_shell(self, command: str, timeout: int = 60) -> dict:
        """执行 Shell 命令，返回 {stdout, stderr, exit_code}"""
        result = await self._sandbox.commands.run(command, timeout=timeout)
        return {
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit_code": result.exit_code,
        }

    async def ensure_uv(self) -> dict:
        """检查 uv 是否存在，不存在则安装"""

    async def ensure_nvm(self) -> dict:
        """检查 nvm 是否存在，不存在则安装"""

    async def use_python_version(self, version: str) -> dict:
        """使用 uv 安装并切换 Python 版本"""

    async def use_node_version(self, version: str) -> dict:
        """使用 nvm 安装并切换 Node.js 版本"""

    async def get_runtime_versions(self) -> dict:
        """查看当前 Python / Node.js / npm / uv 版本"""

    # ── 文件操作 ────────────────────────────────────────────────

    async def write_file(self, path: str, content: str | bytes) -> None:
        """写入文件到沙箱"""
        if isinstance(content, str):
            content = content.encode()
        await self._sandbox.files.write(path, content)

    async def read_file(self, path: str) -> bytes:
        """读取沙箱中的文件"""
        return await self._sandbox.files.read(path)

    async def list_files(self, path: str = "/home/user") -> list[dict]:
        """列出目录文件"""
        entries = await self._sandbox.files.list(path)
        return [{"name": e.name, "type": e.type, "path": e.path} for e in entries]

    # ── 预览 URL ────────────────────────────────────────────────

    async def start_preview_server(self, port: int = 3000, command: str | None = None) -> str:
        """
        启动 Web 预览服务，返回可外部访问的 HTTPS URL。
        如果提供了 command，先执行启动命令（如 `npm start`）。
        """
        if command:
            # 异步启动，不等待完成（服务器持续运行）
            await self._sandbox.commands.run(command, background=True)
            await asyncio.sleep(2)  # 等待服务启动
        host = self._sandbox.get_host(port)
        return f"https://{host}"

    # ── 快照管理 ────────────────────────────────────────────────

    async def create_snapshot_archive(self) -> bytes:
        """
        将沙箱工作目录 /home/user 打包为 tar.gz 返回字节流。
        用于跨消息持久化（保存到 COS/OSS）。
        """
        result = await self.run_shell(
            "cd /home/user && tar -czf /tmp/snapshot.tar.gz . 2>/dev/null; echo 'done'"
        )
        return await self.read_file("/tmp/snapshot.tar.gz")

    async def restore_from_archive(self, archive_bytes: bytes) -> None:
        """
        从 tar.gz 字节流恢复工作目录（新沙箱创建后调用）。
        """
        await self.write_file("/tmp/restore.tar.gz", archive_bytes)
        await self.run_shell(
            "cd /home/user && tar -xzf /tmp/restore.tar.gz 2>/dev/null; echo 'done'"
        )

    async def close(self) -> None:
        """关闭沙箱"""
        await self._sandbox.kill()
```

---

## 4. 沙箱会话管理器

```python
# app/sandbox/snapshot.py

from app.storage import get_storage_client
from app.sandbox.e2b_client import SandboxClient
from app.model.sandbox_session_model import SandboxSessionModel
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

class SandboxSessionManager:
    """
    管理沙箱会话的生命周期：
    - 每个 session 对应一个沙箱会话记录
    - 消息执行开始：创建或恢复沙箱
    - 消息执行完毕：打包上传快照，关闭沙箱
    """

    def __init__(self, db: AsyncSession):
        self._db = db
        self._storage = get_storage_client()  # COS 或 OSS

    async def get_or_create_sandbox(
        self,
        session_id: uuid.UUID
    ) -> SandboxClient:
        """
        获取或创建沙箱：
        1. 查询 sandbox_sessions 表
        2. 如果有快照 URL，下载并恢复到新沙箱
        3. 否则直接创建新沙箱
        """
        session = await self._get_session(session_id)
        sandbox = await SandboxClient.create()

        if session and session.snapshot_url:
            # 从 COS/OSS 下载快照并恢复
            archive = await self._storage.download(session.snapshot_key)
            await sandbox.restore_from_archive(archive)

        # 更新 sandbox_id
        await self._upsert_session(session_id, sandbox.sandbox_id)
        return sandbox

    async def save_snapshot(
        self,
        session_id: uuid.UUID,
        sandbox: SandboxClient,
        message_id: uuid.UUID,
    ) -> str:
        """
        消息执行完毕后，打包沙箱文件并上传到 COS/OSS。
        返回快照 URL。
        """
        archive_bytes = await sandbox.create_snapshot_archive()
        key = f"sandbox-snapshots/{session_id}/{message_id}/snapshot.tar.gz"
        url = await self._storage.upload(
            key=key,
            data=archive_bytes,
            content_type="application/gzip"
        )
        await self._upsert_session(
            session_id,
            sandbox_id=None,
            snapshot_url=url,
            snapshot_key=key,
        )
        return url

    async def list_sandbox_files(
        self,
        sandbox: SandboxClient,
        base_path: str = "/home/user"
    ) -> list[dict]:
        """列出沙箱中所有新创建的文件（用于记录到 attachments 表）"""
        return await sandbox.list_files(base_path)
```

---

## 5. LangChain 工具集划分

不再维护单一 `sandbox_tools.py`，而是按职责拆分工具集，减少单文件复杂度并提升 ReAct 的工具选择准确率。

### 5.1 browser_tools.py

负责浏览器相关能力：

- `search_web`：在沙箱 Playwright 浏览器中打开公开搜索引擎页面并提取结果卡片
- `browse_web`：打开任意网页并提取标题、正文和关键链接
- `start_preview_server`：启动 Web 服务并返回预览 URL

说明：`search_web` 不再依赖 Tavily / Bing API Key，而是在沙箱浏览器中完成搜索。

### 5.2 shell_tools.py

负责 Shell、包管理与运行时版本切换：

- `run_shell`
- `ensure_uv`
- `ensure_nvm`
- `use_python_version`
- `use_node_version`
- `get_runtime_versions`
- `install_python_packages`
- `install_node_packages`

当用户显式要求 `Python 3.12`、`Node 20` 等版本时，必须先调用 `ensure_uv` / `ensure_nvm`，再执行 `use_python_version` / `use_node_version`。

### 5.3 code_tools.py

负责代码执行：

- `run_python`：Jupyter 内核执行 Python，返回 stdout / stderr / results
- `run_nodejs`：执行 Node.js 代码

### 5.4 file_tools.py

负责沙箱文件操作：

- `write_file`
- `read_sandbox_file`
- `list_sandbox_files`

### 5.5 attachment_tools.py

负责对象存储附件与沙箱之间的数据流转：

- `read_attachment`：从 COS/OSS 读取用户上传附件内容
- `download_attachment_to_sandbox`：下载附件到沙箱目录
- `upload_sandbox_file`：上传沙箱产物到 COS/OSS
- `upload_sandbox_archive`：上传完整沙箱快照归档

### 5.6 事件规范

所有工具统一通过事件发布器推送：

- `tool_called`
- `tool_result`
- `preview_url`（仅浏览器/预览相关工具）

事件会先写入 Redis Stream，SSE 订阅端按 `message_id + sequence` 从 Stream 阻塞读取；当消息进入终态时，再批量归档到 PostgreSQL `message_events` 供历史回放。

---

## 6. 沙箱产物上传流程

```
消息执行完毕（summarize_node 结束后）
        │
        ▼
列出沙箱文件（list_sandbox_files）
        │
        ▼
过滤出本次新建/修改的文件
        │
        ▼
打包为 tar.gz（create_snapshot_archive）
        │
        ▼
上传到 COS/OSS
├── 快照存储：sandbox-snapshots/{conv_id}/{msg_id}/snapshot.tar.gz
│   └── 更新 sandbox_sessions 表的 snapshot_url / snapshot_key
│
└── 将每个文件单独记录到 attachments 表（source='sandbox'）
    包含：file_name, storage_url, mime_type
```

---

## 7. 跨消息沙箱恢复流程

```
用户发送第二条消息
        │
        ▼
查询 sandbox_sessions（by session_id）
        │
        ├── 有 snapshot_url？
        │       │
        │       ▼
        │   创建新 E2B 沙箱
        │       │
        │       ▼
        │   从 COS/OSS 下载快照（snapshot_key）
        │       │
        │       ▼
        │   解压到新沙箱 /home/user
        │       │
        │       ▼
        │   继续执行新任务（已有文件可见）
        │
        └── 无快照 → 直接创建空沙箱
```

---

## 8. 环境变量配置

```env
# E2B
E2B_API_KEY=e2b_xxxxxxxxxxxx

# 对象存储（选其一或都配）
# 腾讯 COS
COS_SECRET_ID=AKIDxxxxxxxx
COS_SECRET_KEY=xxxxxxxxxx
COS_REGION=ap-shanghai
COS_BUCKET=chat-bot-files-1234567890

# 阿里 OSS
OSS_ACCESS_KEY_ID=LTAIxxxxxxxx
OSS_ACCESS_KEY_SECRET=xxxxxxxxxx
OSS_ENDPOINT=oss-cn-shanghai.aliyuncs.com
OSS_BUCKET=chat-bot-files

# 存储后端选择
STORAGE_TYPE=cos  # cos | oss
```
