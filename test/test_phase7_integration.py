from __future__ import annotations

import uuid
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.agent.state import PlanStep
from app.lib.config.settings import get_settings
from app.lib.handler.exception import BadRequestError, ConflictError
from app.model import ConfigModel, MessageEventModel, MessageModel, UserModel
from app.sandbox.e2b_client import SandboxClient
from app.service.message_service import MessageService
from app.service.session_service import SessionService
from app.worker.workflow_worker import WorkflowWorker
from test.load_env_file import _load_env_file
from test.phase4_helpers import FakeSandboxManager, FakeStorage, FakeUploadService

_load_env_file()
get_settings.cache_clear()


@pytest_asyncio.fixture
async def db_session_factory():
    engine = create_async_engine(
        get_settings().sqlalchemy_database_uri,
        pool_pre_ping=True,
        poolclass=NullPool,
    )
    async with engine.connect() as connection:
        outer_transaction = await connection.begin()
        session_factory = async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session_factory
        finally:
            await outer_transaction.rollback()
    await engine.dispose()


class _FakeWorkflow:
    def __init__(self, outcomes: list[str]) -> None:
        self._outcomes = outcomes

    async def ainvoke(self, state: dict[str, Any]) -> dict[str, Any]:
        outcome = self._outcomes.pop(0)
        if outcome == "failed":
            return await self._fail_once(state)
        return await self._complete_once(state)

    async def _fail_once(self, state: dict[str, Any]) -> dict[str, Any]:
        publisher = state["event_publisher"]
        step = PlanStep(
            index=1,
            title="安装依赖",
            description="安装依赖并启动旧预览",
            status="pending",
            result_summary=None,
        )
        await publisher.replace_plan([step])
        await publisher.publish(
            {"type": "plan_created", "summary": "准备执行失败场景", "steps": [step]},
            status="running",
            source="planner",
            display_text="准备执行失败场景",
        )
        await publisher.publish(
            {
                "type": "preview_url",
                "url": "https://preview-old.example.com",
                "port": 3000,
            },
            status="running",
            step_index=1,
            source="tool",
            display_text="旧预览地址",
        )
        failed_step = PlanStep(
            **{**step, "status": "failed", "result_summary": "npm install failed"}
        )
        await publisher.sync_step(failed_step, started=True, completed=True)
        await publisher.publish(
            {
                "type": "step_failed",
                "step_index": 1,
                "description": failed_step["description"],
                "error": "npm install failed",
            },
            status="running",
            step_index=1,
            source="executor",
            display_text="npm install failed",
        )
        await publisher.publish(
            {
                "type": "failed",
                "final_answer": "任务失败：npm install failed",
                "error": "npm install failed",
                "preview_urls": ["https://preview-old.example.com"],
            },
            status="failed",
            source="assistant",
            display_text="任务失败：npm install failed",
        )
        return {
            "message_status": "failed",
            "final_answer": "任务失败：npm install failed",
            "preview_urls": ["https://preview-old.example.com"],
        }

    async def _complete_once(self, state: dict[str, Any]) -> dict[str, Any]:
        publisher = state["event_publisher"]
        step = PlanStep(
            index=1,
            title="重新启动预览",
            description="重新安装依赖并启动新预览",
            status="pending",
            result_summary=None,
        )
        await publisher.replace_plan([step])
        await publisher.publish(
            {"type": "plan_created", "summary": "重试后重新规划", "steps": [step]},
            status="running",
            source="planner",
            display_text="重试后重新规划",
        )
        completed_step = PlanStep(
            **{**step, "status": "completed", "result_summary": "新预览已启动"}
        )
        await publisher.sync_step(completed_step, started=True, completed=True)
        await publisher.publish(
            {
                "type": "step_completed",
                "step_index": 1,
                "description": completed_step["description"],
                "result_summary": "新预览已启动",
                "preview_urls": ["https://preview-new.example.com"],
            },
            status="running",
            step_index=1,
            source="executor",
            display_text="新预览已启动",
        )
        await publisher.publish(
            {
                "type": "completed",
                "final_answer": "任务完成，请访问 https://preview-new.example.com",
                "preview_urls": ["https://preview-new.example.com"],
            },
            status="completed",
            source="assistant",
            display_text="任务完成，请访问 https://preview-new.example.com",
        )
        return {
            "message_status": "completed",
            "final_answer": "任务完成，请访问 https://preview-new.example.com",
            "preview_urls": ["https://preview-new.example.com"],
        }


class _SnapshotClient(SandboxClient):
    def __init__(self) -> None:
        self.commands: list[str] = []

    async def run_shell(self, command: str, **_kwargs):
        self.commands.append(command)
        return {"stdout": "", "stderr": "", "exit_code": 0}

    async def read_file(self, path: str) -> bytes:
        assert path == "/tmp/snapshot.tar.gz"
        return b"snapshot"


class _CommandError(Exception):
    exit_code = 127
    stdout = ""
    stderr = "lsof: command not found"


class _FailingCommandRunner:
    async def run(self, *_args, **_kwargs):
        raise _CommandError("Command exited with code 127")


class _FailingSandbox:
    sandbox_id = "sandbox-failing-command"
    commands = _FailingCommandRunner()


async def _create_user(
    db: AsyncSession,
    *,
    with_config: bool = True,
) -> UserModel:
    user = UserModel(
        name=f"u_{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        email_verified=True,
        password="secret",
    )
    db.add(user)
    await db.flush()
    if with_config:
        db.add(
            ConfigModel(
                user_id=user.id,
                llm_config={
                    "base_url": "https://example.com/v1",
                    "api_key": "test-key",
                    "model_name": "gpt-4o-mini",
                    "temperature": 0.2,
                    "max_tokens": 1024,
                },
                agent_config={"max_iterations": 10, "max_retries": 3},
            )
        )
    await db.commit()
    return user


def _make_session_service(db: AsyncSession) -> SessionService:
    return SessionService(
        db,
        storage=FakeStorage(),
        sandbox_manager=FakeSandboxManager(),
        upload_service=FakeUploadService(),
    )


@pytest.mark.asyncio
async def test_phase7_snapshot_archive_excludes_heavy_runtime_directories() -> None:
    client = _SnapshotClient()

    archive = await client.create_snapshot_archive()

    assert archive == b"snapshot"
    assert "--exclude='*/node_modules'" in client.commands[0]
    assert "--exclude='*/__pycache__'" in client.commands[0]
    assert "--exclude='*.pyc'" in client.commands[0]


@pytest.mark.asyncio
async def test_phase7_shell_command_failures_return_tool_results() -> None:
    client = SandboxClient(_FailingSandbox())

    result = await client.run_shell("lsof -i :3000")

    assert result["exit_code"] == 127
    assert result["stderr"] == "lsof: command not found"
    assert "Command exited with code 127" in result["error"]


@pytest.mark.asyncio
async def test_phase7_send_message_rejects_missing_llm_and_active_job(
    db_session_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.service.session_service.notify_workflow_jobs", lambda: None)

    async with db_session_factory() as db:
        user_without_config = await _create_user(db, with_config=False)
        with pytest.raises(BadRequestError):
            await _make_session_service(db).create_message_job(
                session_id="new",
                user_id=user_without_config.id,
                message="你好",
            )

        user = await _create_user(db)
        first = await _make_session_service(db).create_message_job(
            session_id="new",
            user_id=user.id,
            message="创建一个 React 网站",
        )
        with pytest.raises(ConflictError):
            await _make_session_service(db).create_message_job(
                session_id=first.session_id,
                user_id=user.id,
                message="再发一条",
            )


@pytest.mark.asyncio
async def test_phase7_worker_retry_and_history_recovery(
    db_session_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.service.session_service.notify_workflow_jobs", lambda: None)
    fake_workflow = _FakeWorkflow(["failed", "completed"])
    monkeypatch.setattr(
        "app.worker.workflow_worker.get_workflow",
        lambda: fake_workflow,
    )

    async with db_session_factory() as db:
        user = await _create_user(db)
        accepted = await _make_session_service(db).create_message_job(
            session_id="new",
            user_id=user.id,
            message="创建一个可预览的 React 页面",
        )

    worker = WorkflowWorker(
        db_session_factory,
        storage=FakeStorage(),
        recovery_scan_on_start=False,
    )
    async with db_session_factory() as db:
        await worker._run_job(db, accepted.job_id)

    async with db_session_factory() as db:
        failed_message = await db.get(MessageModel, accepted.assistant_message_id)
        assert failed_message is not None
        assert failed_message.status == "failed"
        assert failed_message.content == "任务失败：npm install failed"

        retry = await _make_session_service(db).retry_message(
            session_id=accepted.session_id,
            message_id=accepted.assistant_message_id,
            user_id=user.id,
        )
        assert retry.assistant_message_id == accepted.assistant_message_id

    async with db_session_factory() as db:
        await worker._run_job(db, retry.job_id)

    async with db_session_factory() as db:
        detail = await MessageService(db).get_message_detail(
            session_id=accepted.session_id,
            message_id=accepted.assistant_message_id,
            user_id=user.id,
        )
        assert detail.status == "completed"
        assert detail.content == "任务完成，请访问 https://preview-new.example.com"
        assert [step.status for step in detail.plan_steps] == ["completed"]
        assert detail.preview_urls == ["https://preview-new.example.com"]

        events = (
            await db.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id == accepted.assistant_message_id)
                .order_by(MessageEventModel.sequence)
            )
        ).scalars().all()
        assert [event.sequence for event in events] == [1, 2, 3, 4]
        assert [event.event_type for event in events] == [
            "queued",
            "plan_created",
            "step_completed",
            "completed",
        ]
        assert "preview-old" not in str([event.event_data for event in events])
