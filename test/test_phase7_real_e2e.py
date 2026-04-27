from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import os
from typing import Any, cast
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.lib.config.settings import get_settings
from app.lib.storage.object import get_storage_client
from app.model import (
    AttachmentModel,
    ConfigModel,
    MessageEventModel,
    MessageModel,
    SandboxSessionModel,
    SessionModel,
    UserModel,
)
from app.sandbox.e2b_client import SandboxClient
from app.sandbox.snapshot import SandboxSessionManager
from app.service.session_service import SessionService
from app.service.upload_service import UploadService
from app.worker.workflow_worker import WorkflowWorker
from test.load_env_file import _load_env_file

_load_env_file()
cast(Any, get_settings).cache_clear()

pytestmark = pytest.mark.skipif(
    os.getenv("CHAT_BOT_REAL_E2E") != "1",
    reason="设置 CHAT_BOT_REAL_E2E=1 才运行真实 LLM/E2B/COS 慢速 E2E",
)


@dataclass(slots=True)
class RealE2EResult:
    elapsed_sec: float
    message: MessageModel
    events: list[MessageEventModel]
    preview_url: str | None
    snapshot_saved: bool

    @property
    def event_types(self) -> list[str]:
        return [event.event_type for event in self.events]


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(
        get_settings().sqlalchemy_database_uri,
        pool_pre_ping=True,
    )
    try:
        yield async_sessionmaker(
            bind=engine,
            expire_on_commit=False,
            autoflush=False,
        )
    finally:
        await engine.dispose()


class RealE2ERunner:
    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory
        self._storage = get_storage_client()
        self._user_id: uuid.UUID | None = None
        self._session_ids: list[uuid.UUID] = []

    async def run(
        self,
        task: str,
        *,
        attachment: tuple[str, bytes, str] | None = None,
    ) -> RealE2EResult:
        async with self._session_factory() as db:
            user = await self._create_temp_user(db)
            self._user_id = user.id
            service = self._make_session_service(db)

            if attachment is None:
                accepted = await service.create_message_job(
                    session_id="new",
                    user_id=user.id,
                    message=task,
                )
            else:
                session = await service.create_session(
                    user_id=user.id, title="phase7-real-e2e"
                )
                self._session_ids.append(session.id)
                file_name, file_content, content_type = attachment
                attachment_record = await UploadService(
                    db=db, storage=self._storage
                ).upload_user_file(
                    user_id=user.id,
                    session_id=session.id,
                    file_name=file_name,
                    file_content=file_content,
                    content_type=content_type,
                )
                accepted = await service.create_message_job(
                    session_id=session.id,
                    user_id=user.id,
                    message=task,
                    attachment_ids=[attachment_record.id],
                )

            if accepted.session_id not in self._session_ids:
                self._session_ids.append(accepted.session_id)
            job_id = accepted.job_id

        worker = WorkflowWorker(
            self._session_factory,
            storage=self._storage,
            recovery_scan_on_start=False,
        )
        started = datetime.now(UTC)
        async with self._session_factory() as db:
            await worker._run_job(db, job_id)
        elapsed_sec = (datetime.now(UTC) - started).total_seconds()

        async with self._session_factory() as db:
            message = await db.get(MessageModel, accepted.assistant_message_id)
            assert message is not None
            events = (
                (
                    await db.execute(
                        select(MessageEventModel)
                        .where(
                            MessageEventModel.message_id
                            == accepted.assistant_message_id
                        )
                        .order_by(MessageEventModel.sequence)
                    )
                )
                .scalars()
                .all()
            )
            sandbox_row = await db.scalar(
                select(SandboxSessionModel).where(
                    SandboxSessionModel.session_id == accepted.session_id
                )
            )
            return RealE2EResult(
                elapsed_sec=elapsed_sec,
                message=message,
                events=events,
                preview_url=(
                    sandbox_row.preview_url if sandbox_row is not None else None
                ),
                snapshot_saved=bool(sandbox_row and sandbox_row.snapshot_key),
            )

    async def cleanup(self) -> None:
        async with self._session_factory() as db:
            for session_id in self._session_ids:
                await self._cleanup_session(db, session_id)
            if self._user_id is not None:
                await db.execute(
                    delete(ConfigModel).where(ConfigModel.user_id == self._user_id)
                )
                await db.execute(delete(UserModel).where(UserModel.id == self._user_id))
                await db.commit()

    async def _create_temp_user(self, db: AsyncSession) -> UserModel:
        source_config = await db.scalar(
            select(ConfigModel).where(ConfigModel.llm_config.is_not(None)).limit(1)
        )
        if source_config is None or source_config.llm_config is None:
            pytest.skip("数据库中没有可复用的真实 llm_config")

        user = UserModel(
            name=f"e2e{uuid.uuid4().hex[:6]}",
            email=f"e2e-{uuid.uuid4().hex[:8]}@example.com",
            email_verified=True,
            password="phase7-real-e2e",
        )
        db.add(user)
        await db.flush()
        db.add(
            ConfigModel(
                user_id=user.id,
                llm_config=source_config.llm_config,
                agent_config={
                    "max_iterations": 10,
                    "max_retries": 2,
                    "max_search_results": 3,
                },
            )
        )
        await db.commit()
        return user

    def _make_session_service(self, db: AsyncSession) -> SessionService:
        return SessionService(
            db,
            storage=self._storage,
            sandbox_manager=SandboxSessionManager(db=db, storage=self._storage),
            upload_service=UploadService(db=db, storage=self._storage),
        )

    async def _cleanup_session(self, db: AsyncSession, session_id: uuid.UUID) -> None:
        storage_keys: list[str] = []
        sandbox_row = await db.scalar(
            select(SandboxSessionModel).where(
                SandboxSessionModel.session_id == session_id
            )
        )
        if sandbox_row is not None:
            if sandbox_row.snapshot_key:
                storage_keys.append(sandbox_row.snapshot_key)
            if sandbox_row.preview_sandbox_id:
                try:
                    sandbox = await SandboxClient.connect(
                        sandbox_row.preview_sandbox_id
                    )
                    await sandbox.close()
                except Exception:
                    pass

        attachments = (
            (
                await db.execute(
                    select(AttachmentModel).where(
                        AttachmentModel.session_id == session_id
                    )
                )
            )
            .scalars()
            .all()
        )
        storage_keys.extend(attachment.storage_key for attachment in attachments)

        await db.execute(delete(SessionModel).where(SessionModel.id == session_id))
        await db.commit()

        for key in dict.fromkeys(storage_keys):
            try:
                await self._storage.delete(key)
            except Exception:
                pass


@pytest_asyncio.fixture
async def real_e2e_runner(session_factory):
    runner = RealE2ERunner(session_factory)
    try:
        yield runner
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_real_static_preview_workflow(real_e2e_runner: RealE2ERunner) -> None:
    result = await real_e2e_runner.run(
        "请创建一个最简单的静态网页，页面只显示 Phase7 E2E OK。"
        "请写入 /home/user/phase7-e2e/index.html，然后用 python3 -m http.server 3000 启动预览，并返回 preview_url。"
        "启动预览请只使用 start_preview_server 工具，不要使用 lsof/netstat/ss 检查端口。"
    )

    assert result.message.status == "completed"
    assert result.preview_url
    assert result.snapshot_saved is True
    assert "plan_created" in result.event_types
    assert "file_created" in result.event_types
    assert "preview_url" in result.event_types

    # 真实链路中允许步骤失败后重规划，只要最终完成即可。
    if "step_failed" in result.event_types:
        assert "plan_updated" in result.event_types


@pytest.mark.asyncio
async def test_real_csv_attachment_workflow(real_e2e_runner: RealE2ERunner) -> None:
    csv_content = b"month,revenue\nJan,100\nFeb,230\nMar,170\n"
    result = await real_e2e_runner.run(
        "读取 CSV 附件，使用 Python 标准库计算 revenue 总和，并生成一个 SVG 柱状图文件。"
        "不要安装第三方绘图库。请把结果摘要写入最终回答，并上传生成的 SVG 文件作为沙箱产物。",
        attachment=("revenue.csv", csv_content, "text/csv"),
    )

    assert result.message.status == "completed", [
        event.event_data for event in result.events
    ]
    assert "read_attachment" in str([event.event_data for event in result.events])
    assert "run_python" in str([event.event_data for event in result.events])
    assert "upload_sandbox_file" in str([event.event_data for event in result.events])


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("CHAT_BOT_REAL_E2E_HEAVY") != "1",
    reason="设置 CHAT_BOT_REAL_E2E_HEAVY=1 才运行 React/Vite 慢速真实 E2E",
)
async def test_real_react_vite_preview_workflow(real_e2e_runner: RealE2ERunner) -> None:
    result = await real_e2e_runner.run(
        "创建一个最小 React/Vite 应用，页面显示 Phase7 React Vite OK。"
        "请安装依赖（可能耗时 30 秒或更久），启动 dev server，并返回 preview_url。"
    )

    assert result.message.status == "completed"
    assert result.preview_url
    assert "preview_url" in result.event_types


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("CHAT_BOT_REAL_E2E_HEAVY") != "1",
    reason="设置 CHAT_BOT_REAL_E2E_HEAVY=1 才运行 Next.js 慢速真实 E2E",
)
async def test_real_nextjs_preview_workflow(real_e2e_runner: RealE2ERunner) -> None:
    result = await real_e2e_runner.run(
        "创建一个最小 Next.js 应用，页面显示 Phase7 Next OK。"
        "请安装依赖（可能耗时 30 秒或更久），启动 dev server，并返回 preview_url。"
    )

    assert result.message.status == "completed"
    assert result.preview_url
    assert "preview_url" in result.event_types
