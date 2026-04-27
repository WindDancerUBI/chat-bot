from __future__ import annotations

import os
from types import SimpleNamespace
import uuid


class FakeEventPublisher:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.replaced_plans: list[list[dict]] = []
        self.synced_steps: list[dict] = []
        self.answer_chunks: list[str] = []

    async def publish(
        self,
        event: dict,
        *,
        status: str,
        step_index: int | None = None,
        source: str = "system",
        display_text: str | None = None,
    ) -> dict:
        payload = {
            "event": event,
            "status": status,
            "step_index": step_index,
            "source": source,
            "display_text": display_text,
        }
        self.events.append(payload)
        return payload

    async def emit_answer_chunk(self, chunk: str) -> dict:
        self.answer_chunks.append(chunk)
        return {"chunk": chunk}

    async def replace_plan(self, steps: list[dict]) -> list[dict]:
        snapshot = [dict(step) for step in steps]
        self.replaced_plans.append(snapshot)
        return snapshot

    async def sync_step(
        self,
        step: dict,
        *,
        started: bool = False,
        completed: bool = False,
    ) -> dict:
        payload = {
            "step": dict(step),
            "started": started,
            "completed": completed,
        }
        self.synced_steps.append(payload)
        return payload

    async def fail(
        self,
        message: str,
        *,
        step_index: int | None = None,
        source: str = "system",
    ) -> dict:
        return await self.publish(
            {"type": "error", "error": message},
            status="failed",
            step_index=step_index,
            source=source,
            display_text=message,
        )


class FakeStorage:
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects = objects or {}
        self.download_calls: list[str] = []

    async def download(self, key: str) -> bytes:
        self.download_calls.append(key)
        return self.objects[key]


class FakeSandbox:
    def __init__(self, sandbox_id: str = "sandbox-test") -> None:
        self.sandbox_id = sandbox_id
        self.calls: list[tuple[str, dict]] = []
        self.files: dict[str, bytes] = {}
        self.preview_url = "https://preview.example.com"
        self.archive_bytes = b"snapshot-bytes"
        self.python_result = {
            "stdout": ["python-ok"],
            "stderr": [],
            "error": None,
            "results": [],
        }
        self.run_shell_results: dict[str, dict] = {}

    async def run_shell(
        self,
        command: str,
        cwd: str | None = None,
        timeout: int = 60,
        background: bool = False,
        **_kwargs,
    ):
        self.calls.append(
            (
                "run_shell",
                {
                    "command": command,
                    "cwd": cwd,
                    "timeout": timeout,
                    "background": background,
                },
            )
        )
        if command in self.run_shell_results:
            return self.run_shell_results[command]
        return {"stdout": "", "stderr": "", "exit_code": 0}

    async def ensure_uv(self, cwd: str | None = None):
        self.calls.append(("ensure_uv", {"cwd": cwd}))
        return {"stdout": "uv 1.0.0", "stderr": "", "exit_code": 0}

    async def ensure_nvm(self, cwd: str | None = None):
        self.calls.append(("ensure_nvm", {"cwd": cwd}))
        return {"stdout": "0.40.3", "stderr": "", "exit_code": 0}

    async def use_python_version(self, version: str, cwd: str | None = None):
        self.calls.append(("use_python_version", {"version": version, "cwd": cwd}))
        return {"stdout": version, "stderr": "", "exit_code": 0}

    async def use_node_version(self, version: str, cwd: str | None = None):
        self.calls.append(("use_node_version", {"version": version, "cwd": cwd}))
        return {"stdout": version, "stderr": "", "exit_code": 0}

    async def get_runtime_versions(self, cwd: str | None = None):
        self.calls.append(("get_runtime_versions", {"cwd": cwd}))
        return {
            "stdout": "v20.0.0\n10.0.0\nuv 1.0.0\nPython 3.12.0",
            "stderr": "",
            "exit_code": 0,
        }

    async def run_python(self, code: str):
        self.calls.append(("run_python", {"code": code}))
        return self.python_result

    async def write_file(self, path: str, content):
        self.calls.append(("write_file", {"path": path}))
        if isinstance(content, str):
            self.files[path] = content.encode("utf-8")
        else:
            self.files[path] = bytes(content)

    async def read_file(self, path: str) -> bytes:
        self.calls.append(("read_file", {"path": path}))
        return self.files[path]

    async def list_files(self, directory: str):
        self.calls.append(("list_files", {"directory": directory}))
        entries = []
        for path in sorted(self.files):
            if os.path.dirname(path) == directory:
                entries.append(
                    SimpleNamespace(name=os.path.basename(path), path=path, type="file")
                )
        return entries

    async def start_preview_server(
        self, *, port: int = 3000, command: str | None = None
    ):
        self.calls.append(("start_preview_server", {"port": port, "command": command}))
        return self.preview_url

    async def create_snapshot_archive(self) -> bytes:
        self.calls.append(("create_snapshot_archive", {}))
        return self.archive_bytes


class FakeSandboxManager:
    def __init__(self, sandbox: FakeSandbox | None = None) -> None:
        self.sandbox = sandbox or FakeSandbox()
        self.calls = 0
        self.preview_registrations: list[dict] = []
        self.preview_refresh_calls: list[uuid.UUID] = []
        self.refreshed_preview_url: str | None = None

    async def get_or_create_sandbox(self, _session_id):
        self.calls += 1
        return self.sandbox

    async def register_preview_sandbox(
        self,
        session_id,
        *,
        sandbox_id: str,
        url: str,
    ) -> None:
        self.preview_registrations.append(
            {
                "session_id": session_id,
                "sandbox_id": sandbox_id,
                "url": url,
            }
        )

    async def refresh_preview_url(self, session_id: uuid.UUID) -> str | None:
        self.preview_refresh_calls.append(session_id)
        return self.refreshed_preview_url


class FakeUploadService:
    def __init__(self) -> None:
        self.output_uploads: list[dict] = []
        self.archive_uploads: list[dict] = []

    async def upload_sandbox_output(
        self,
        *,
        session_id,
        message_id,
        file_name: str,
        file_content: bytes,
    ):
        payload = {
            "session_id": session_id,
            "message_id": message_id,
            "file_name": file_name,
            "file_content": file_content,
        }
        self.output_uploads.append(payload)
        return SimpleNamespace(
            id=uuid.uuid4(),
            file_name=file_name,
            storage_url=f"https://storage.example.com/{file_name}",
            storage_key=f"sandbox/{file_name}",
        )

    async def upload_sandbox_archive(
        self,
        *,
        session_id,
        message_id,
        archive_bytes: bytes,
    ):
        payload = {
            "session_id": session_id,
            "message_id": message_id,
            "archive_bytes": archive_bytes,
        }
        self.archive_uploads.append(payload)
        return (
            "https://storage.example.com/snapshot.tar.gz",
            "sandbox-snapshots/snapshot.tar.gz",
        )


class FakeRedisStreamClient:
    def __init__(self) -> None:
        self._strings: dict[str, int] = {}
        self._streams: dict[str, list[tuple[str, dict[str, str]]]] = {}

    async def incr(self, key: str) -> int:
        value = self._strings.get(key, 0) + 1
        self._strings[key] = value
        return value

    async def xadd(self, key: str, fields: dict[str, str]) -> str:
        stream = self._streams.setdefault(key, [])
        stream_id = f"{len(stream) + 1}-0"
        stream.append((stream_id, dict(fields)))
        return stream_id

    async def xrange(
        self, key: str, min: str = "-", max: str = "+"
    ) -> list[tuple[str, dict[str, str]]]:
        del min, max
        return list(self._streams.get(key, []))

    async def xread(
        self,
        streams: dict[str, str],
        block: int | None = None,
    ) -> list[tuple[str, list[tuple[str, dict[str, str]]]]]:
        del block
        key, last_id = next(iter(streams.items()))
        entries = self._streams.get(key, [])
        if last_id == "$":
            return []

        threshold = self._stream_index(last_id)
        matched = [
            (entry_id, data)
            for entry_id, data in entries
            if self._stream_index(entry_id) > threshold
        ]
        if not matched:
            return []
        return [(key, matched)]

    async def expire(self, key: str, seconds: int) -> bool:
        del key, seconds
        return True

    async def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            deleted += int(key in self._strings or key in self._streams)
            self._strings.pop(key, None)
            self._streams.pop(key, None)
        return deleted

    @staticmethod
    def _stream_index(stream_id: str) -> int:
        return int(stream_id.split("-", maxsplit=1)[0])


def make_attachment(
    *,
    file_name: str = "notes.txt",
    mime_type: str | None = "text/plain",
    storage_key: str = "uploads/demo/notes.txt",
    content: str | None = None,
    summary: str | None = None,
):
    return {
        "id": str(uuid.uuid4()),
        "file_name": file_name,
        "mime_type": mime_type,
        "storage_url": f"https://example.com/{storage_key}",
        "storage_key": storage_key,
        "source": "upload",
        "content": content,
        "summary": summary,
        "local_path": None,
    }


def make_plan_step(
    index: int,
    description: str,
    *,
    title: str | None = None,
    status: str = "pending",
    result_summary: str | None = None,
):
    return {
        "index": index,
        "title": title,
        "description": description,
        "status": status,
        "result_summary": result_summary,
    }


def make_step_result(
    step_index: int,
    result_summary: str,
    *,
    description: str = "已完成步骤",
):
    return {
        "step_index": step_index,
        "title": None,
        "description": description,
        "status": "completed",
        "result_summary": result_summary,
    }


def make_state(**overrides):
    state = {
        "user_input": "请生成一个 React 网站并给出预览地址",
        "session_id": uuid.uuid4(),
        "message_id": uuid.uuid4(),
        "job_id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "attachments": [],
        "plan_steps": [],
        "current_step_index": 0,
        "replan_count": 0,
        "messages": [],
        "step_results": [],
        "sandbox_id": None,
        "sandbox_client": None,
        "sandbox_root": "/home/user",
        "sandbox_manager": FakeSandboxManager(),
        "storage": FakeStorage(),
        "upload_service": FakeUploadService(),
        "message_status": "queued",
        "preview_urls": [],
        "final_answer": None,
        "event_publisher": FakeEventPublisher(),
        "llm_config": {
            "base_url": "https://example.com/v1",
            "api_key": "test-key",
            "model_name": "gpt-4o-mini",
            "temperature": 0.2,
            "max_tokens": 1024,
        },
        "agent_config": {"max_retries": 3},
        "multimodal_enabled": False,
        "current_error": None,
    }
    state.update(overrides)
    return state
