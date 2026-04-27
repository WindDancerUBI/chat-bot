from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from shlex import quote
from typing import Any, cast

import httpx
from e2b.sandbox.filesystem.filesystem import EntryInfo
from e2b_code_interpreter import AsyncSandbox

from app.lib.config.settings import get_settings
from app.lib.handler.exception import BadRequestError

_DEFAULT_WORKDIR = "/home/user"
_DEFAULT_VENV_PATH = ".venv"


@dataclass(slots=True)
class SandboxFileEntry:
    name: str
    path: str
    type: str


class SandboxClient:
    """E2B 沙箱客户端封装。"""

    def __init__(self, sandbox: AsyncSandbox) -> None:
        self._sandbox = sandbox

    @staticmethod
    def _get_api_key() -> str:
        settings = get_settings()
        api_key = settings.e2b_api_key.strip()
        if not api_key:
            raise BadRequestError("E2B_API_KEY 未配置，无法创建沙箱")
        return api_key

    @classmethod
    async def create(cls, timeout: int | None = None) -> "SandboxClient":
        settings = get_settings()
        sandbox = await AsyncSandbox.create(
            api_key=cls._get_api_key(),
            timeout=settings.e2b_sandbox_timeout if timeout is None else timeout,
        )
        return cls(sandbox)

    @classmethod
    async def connect(
        cls,
        sandbox_id: str,
        timeout: int | None = None,
    ) -> "SandboxClient":
        sandbox = cast(
            AsyncSandbox,
            await AsyncSandbox.connect(
                sandbox_id,
                api_key=cls._get_api_key(),
                timeout=timeout,
            ),
        )
        return cls(sandbox)

    @property
    def sandbox_id(self) -> str:
        return self._sandbox.sandbox_id

    async def run_python(
        self,
        code: str,
        on_stdout: Callable[[Any], Any | Awaitable[Any]] | None = None,
        on_stderr: Callable[[Any], Any | Awaitable[Any]] | None = None,
    ) -> dict[str, Any]:
        execution = await self._sandbox.run_code(
            code,
            on_stdout=on_stdout,
            on_stderr=on_stderr,
        )
        return {
            "stdout": execution.logs.stdout,
            "stderr": execution.logs.stderr,
            "error": execution.error.value if execution.error else None,
            "results": [result.data for result in execution.results],
        }

    async def run_shell(
        self,
        command: str,
        timeout: int = 60,
        background: bool = False,
        cwd: str | None = None,
        envs: dict[str, str] | None = None,
        use_project_runtime: bool = True,
    ) -> dict[str, Any]:
        effective_cwd = cwd or _DEFAULT_WORKDIR
        prepared_command = self._prepare_shell_command(
            command,
            use_project_runtime=use_project_runtime,
        )
        try:
            result = await self._sandbox.commands.run(
                prepared_command,
                background=background,
                cwd=effective_cwd,
                envs=envs,
                timeout=timeout,
            )
        except Exception as exc:
            return {
                "stdout": _get_exception_attr(exc, "stdout", ""),
                "stderr": _get_exception_attr(exc, "stderr", str(exc)),
                "exit_code": int(_get_exception_attr(exc, "exit_code", 1) or 1),
                "error": str(exc),
            }
        if background:
            return {
                "process": result,
                "stdout": None,
                "stderr": None,
                "exit_code": None,
            }
        return {
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit_code": result.exit_code,
        }

    async def use_node_version(
        self,
        version: str,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_nvm(cwd=cwd)
        safe_version = quote(version)
        return await self.run_shell(
            (
                'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"; '
                '[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"; '
                f"printf '%s\\n' {safe_version} > .nvmrc && "
                f"nvm install {safe_version} && "
                f"nvm use {safe_version} && "
                "node -v && npm -v"
            ),
            timeout=300,
            cwd=cwd,
            use_project_runtime=False,
        )

    async def use_python_version(
        self,
        version: str,
        cwd: str | None = None,
        venv_path: str = _DEFAULT_VENV_PATH,
    ) -> dict[str, Any]:
        await self.ensure_uv(cwd=cwd)
        safe_version = quote(version)
        safe_venv_path = quote(venv_path)
        return await self.run_shell(
            (
                'export PATH="$HOME/.local/bin:$PATH"; '
                f"uv python install {safe_version} && "
                f"uv venv --python {safe_version} {safe_venv_path} && "
                f"{safe_venv_path}/bin/python --version"
            ),
            timeout=300,
            cwd=cwd,
            use_project_runtime=False,
        )

    async def ensure_nvm(self, cwd: str | None = None) -> dict[str, Any]:
        return await self.run_shell(
            (
                'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"; '
                'if [ ! -s "$NVM_DIR/nvm.sh" ]; then '
                "  curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh "
                '| PROFILE=/dev/null NVM_DIR="$NVM_DIR" bash; '
                "fi; "
                '. "$NVM_DIR/nvm.sh"; '
                "nvm --version"
            ),
            timeout=180,
            cwd=cwd,
            use_project_runtime=False,
        )

    async def ensure_uv(self, cwd: str | None = None) -> dict[str, Any]:
        return await self.run_shell(
            (
                'export PATH="$HOME/.local/bin:$PATH"; '
                "if ! command -v uv >/dev/null 2>&1; then "
                "  curl -LsSf https://astral.sh/uv/install.sh | sh; "
                "fi; "
                "uv --version"
            ),
            timeout=180,
            cwd=cwd,
            use_project_runtime=False,
        )

    async def get_runtime_versions(self, cwd: str | None = None) -> dict[str, Any]:
        return await self.run_shell(
            "(node -v 2>/dev/null || echo 'node: not found') "
            "&& (npm -v 2>/dev/null || echo 'npm: not found') "
            "&& (uv --version 2>/dev/null || echo 'uv: not found') "
            "&& (python --version 2>&1 || echo 'python: not found')",
            cwd=cwd,
        )

    async def write_file(self, path: str, content: str | bytes) -> None:
        await self._sandbox.files.write(path, content)

    async def read_file(self, path: str) -> bytes:
        content = await self._sandbox.files.read(path, format="bytes")
        return bytes(content)

    async def list_files(
        self, directory: str = _DEFAULT_WORKDIR
    ) -> list[SandboxFileEntry]:
        entries = await self._sandbox.files.list(directory)
        return [self._serialize_entry(entry) for entry in entries]

    async def start_preview_server(
        self,
        port: int = 3000,
        command: str | None = None,
        timeout: float = 30,
        poll_interval: float = 1,
    ) -> str:
        if command:
            # Use nohup so the preview server keeps running after the command session exits.
            persistent_command = (
                f"nohup sh -lc {quote(command)} >/tmp/preview-{port}.log 2>&1 &"
            )
            await self._sandbox.commands.run(
                persistent_command,
                background=False,
                cwd=_DEFAULT_WORKDIR,
            )
        url = self.get_preview_url(port=port)
        await self._wait_for_port(url, timeout=timeout, poll_interval=poll_interval)
        return url

    def get_preview_url(self, *, port: int = 3000) -> str:
        return f"https://{self._sandbox.get_host(port)}"

    async def refresh_timeout(self, timeout: int | None = None) -> None:
        await self._sandbox.connect(timeout=timeout)

    async def create_snapshot_archive(self) -> bytes:
        result = await self.run_shell(
            "tar --exclude='*/node_modules' --exclude='*/__pycache__' "
            "--exclude='*.pyc' -czf /tmp/snapshot.tar.gz -C /home/user .",
            timeout=300,
        )
        if result["exit_code"] != 0:
            raise RuntimeError(f"failed to create sandbox snapshot: {result['stderr']}")
        return await self.read_file("/tmp/snapshot.tar.gz")

    async def restore_from_archive(self, archive_bytes: bytes) -> None:
        await self.write_file("/tmp/restore.tar.gz", archive_bytes)
        result = await self.run_shell(
            "mkdir -p /home/user && tar -xzf /tmp/restore.tar.gz -C /home/user",
            timeout=300,
        )
        if result["exit_code"] != 0:
            raise RuntimeError(
                f"failed to restore sandbox snapshot: {result['stderr']}"
            )

    async def close(self) -> None:
        await self._sandbox.kill()

    async def _wait_for_port(
        self,
        url: str,
        timeout: float = 30,
        poll_interval: float = 1,
    ) -> None:
        deadline = asyncio.get_running_loop().time() + timeout
        async with httpx.AsyncClient(follow_redirects=True, timeout=5) as client:
            while True:
                try:
                    response = await client.get(url)
                    if response.status_code < 500:
                        return
                except httpx.HTTPError:
                    pass

                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError(
                        f"preview server did not become ready in time: {url}"
                    )
                await asyncio.sleep(poll_interval)

    @staticmethod
    def _serialize_entry(entry: EntryInfo) -> SandboxFileEntry:
        return SandboxFileEntry(
            name=entry.name,
            path=entry.path,
            type=entry.type.value if entry.type is not None else "unknown",
        )

    @staticmethod
    def _prepare_shell_command(command: str, use_project_runtime: bool = True) -> str:
        if not use_project_runtime:
            return command

        runtime_bootstrap = " ".join(
            [
                'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}";',
                '[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh";',
                "if [ -f .nvmrc ]; then nvm use --silent >/dev/null 2>&1 || true; fi;",
                'export PATH="$HOME/.local/bin:$PATH";',
                "if [ -f .venv/bin/activate ]; then . .venv/bin/activate; fi;",
            ]
        )
        return f"{runtime_bootstrap} {command}"


def _get_exception_attr(exc: Exception, name: str, default: Any) -> Any:
    value = getattr(exc, name, None)
    if value is not None:
        return value
    context = getattr(exc, "context", None)
    if context is not None:
        value = getattr(context, name, None)
        if value is not None:
            return value
    return default
