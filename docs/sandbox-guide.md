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
- **Web 服务预览**：启动 HTTP 服务后，通过 `sandbox.get_host(3000)` 获取预览 URL

---

## 3. E2B 客户端封装

```python
# app/sandbox/e2b_client.py

from e2b_code_interpreter import AsyncSandbox
from typing import AsyncGenerator
import asyncio

class SandboxClient:
    """E2B 沙箱客户端，与一个 conversation 绑定"""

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
    - 每个 conversation 对应一个沙箱会话记录
    - 消息执行开始：创建或恢复沙箱
    - 消息执行完毕：打包上传快照，关闭沙箱
    """

    def __init__(self, db: AsyncSession):
        self._db = db
        self._storage = get_storage_client()  # COS 或 OSS

    async def get_or_create_sandbox(
        self,
        conversation_id: uuid.UUID
    ) -> SandboxClient:
        """
        获取或创建沙箱：
        1. 查询 sandbox_sessions 表
        2. 如果有快照 URL，下载并恢复到新沙箱
        3. 否则直接创建新沙箱
        """
        session = await self._get_session(conversation_id)
        sandbox = await SandboxClient.create()

        if session and session.snapshot_url:
            # 从 COS/OSS 下载快照并恢复
            archive = await self._storage.download(session.snapshot_key)
            await sandbox.restore_from_archive(archive)

        # 更新 sandbox_id
        await self._upsert_session(conversation_id, sandbox.sandbox_id)
        return sandbox

    async def save_snapshot(
        self,
        conversation_id: uuid.UUID,
        sandbox: SandboxClient,
        message_id: uuid.UUID,
    ) -> str:
        """
        消息执行完毕后，打包沙箱文件并上传到 COS/OSS。
        返回快照 URL。
        """
        archive_bytes = await sandbox.create_snapshot_archive()
        key = f"sandbox-snapshots/{conversation_id}/{message_id}/snapshot.tar.gz"
        url = await self._storage.upload(
            key=key,
            data=archive_bytes,
            content_type="application/gzip"
        )
        await self._upsert_session(
            conversation_id,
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

## 5. LangChain 沙箱工具定义

```python
# app/agent/tools/sandbox_tools.py

from langchain_core.tools import tool
from app.sandbox.e2b_client import SandboxClient

def create_sandbox_tools(sandbox: SandboxClient, event_queue) -> list:
    """
    根据当前沙箱实例，动态创建工具列表。
    每个工具执行时会向 event_queue 推送事件。
    """

    @tool
    async def run_python(code: str) -> str:
        """
        在安全沙箱中执行 Python 代码。
        适用场景：数据分析、绘图、文件处理、安装依赖等。
        输入：Python 代码字符串
        输出：代码执行结果（stdout + stderr）
        """
        await event_queue.put({"type": "tool_called", "tool": "run_python", "input": code[:200]})
        result = await sandbox.run_python(code)
        output = "\n".join(result["stdout"]) if result["stdout"] else ""
        if result["error"]:
            output += f"\nError: {result['error']}"
        await event_queue.put({"type": "tool_result", "tool": "run_python", "output": output[:500]})
        return output

    @tool
    async def run_nodejs(code: str) -> str:
        """
        在安全沙箱中执行 Node.js 代码。
        适用场景：前端代码测试、npm 包操作、JSON 处理等。
        """
        await event_queue.put({"type": "tool_called", "tool": "run_nodejs", "input": code[:200]})
        result = await sandbox.run_shell(f"node -e {repr(code)}")
        output = result["stdout"] + result["stderr"]
        await event_queue.put({"type": "tool_result", "tool": "run_nodejs", "output": output[:500]})
        return output

    @tool
    async def run_shell(command: str) -> str:
        """
        在安全沙箱中执行 Shell 命令。
        适用场景：文件操作、安装软件包、运行脚本等。
        """
        await event_queue.put({"type": "tool_called", "tool": "run_shell", "input": command})
        result = await sandbox.run_shell(command)
        output = result["stdout"] + result["stderr"]
        await event_queue.put({"type": "tool_result", "tool": "run_shell", "output": output[:500]})
        return output

    @tool
    async def write_file(path: str, content: str) -> str:
        """
        在沙箱中写入文件。
        path：文件路径（如 /home/user/app/index.html）
        content：文件内容
        """
        await event_queue.put({"type": "tool_called", "tool": "write_file", "input": f"{path} ({len(content)} chars)"})
        await sandbox.write_file(path, content)
        await event_queue.put({"type": "tool_result", "tool": "write_file", "output": f"文件已写入: {path}"})
        return f"文件已成功写入: {path}"

    @tool
    async def read_sandbox_file(path: str) -> str:
        """读取沙箱中指定路径的文件内容"""
        content = await sandbox.read_file(path)
        return content.decode("utf-8", errors="replace")

    @tool
    async def list_sandbox_files(directory: str = "/home/user") -> str:
        """列出沙箱指定目录下的文件"""
        files = await sandbox.list_files(directory)
        return "\n".join(f"{f['type']}: {f['path']}" for f in files)

    @tool
    async def start_preview_server(port: int = 3000, start_command: str = "") -> str:
        """
        在沙箱中启动 HTTP 服务器并返回预览 URL。
        适用场景：预览网页、展示前端项目等。
        port：端口号（默认 3000）
        start_command：启动命令（如 "python -m http.server 3000" 或 "npm start"），
                       留空时默认用 python 启动简单 HTTP 服务
        """
        if not start_command:
            start_command = f"cd /home/user && python3 -m http.server {port}"
        url = await sandbox.start_preview_server(port=port, command=start_command)
        await event_queue.put({
            "type": "preview_url",
            "url": url,
            "port": port,
        })
        return f"预览服务已启动，访问地址：{url}"

    return [run_python, run_nodejs, run_shell, write_file, read_sandbox_file,
            list_sandbox_files, start_preview_server]
```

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
查询 sandbox_sessions（by conversation_id）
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
STORAGE_BACKEND=cos  # cos | oss
```
