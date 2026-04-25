from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import uuid
from typing import Any, cast

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.builder import LLMBuilder
from app.agent.event_publisher import DbEventPublisher
from app.agent.state import AgentState, AttachmentContext
from app.agent.workflow import get_workflow
from app.lib.config.settings import get_settings
from app.lib.storage.object import get_storage_client
from app.lib.storage.object.base import ObjectStorage
from app.lib.storage.postgres import get_postgres
from app.model import AttachmentModel, ConfigModel, MessageModel, SessionModel, WorkflowJobModel
from app.sandbox.snapshot import SandboxSessionManager
from app.service.upload_service import UploadService

logger = logging.getLogger(__name__)

_CLAIMABLE_JOB_STATUSES = ("queued", "retrying")
_TERMINAL_MESSAGE_STATUSES = ("completed", "failed", "cancelled")
_DEFAULT_AGENT_CONFIG: dict[str, Any] = {
    "max_iterations": 10,
    "max_retries": 3,
    "max_search_results": 5,
}


class WorkflowJobSignal:
    """进程内任务唤醒信号，避免空闲时持续查询数据库。"""

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def notify(self) -> None:
        self._event.set()

    async def wait(self, timeout: float | None = None) -> None:
        notified = False
        try:
            if timeout is None:
                await self._event.wait()
            else:
                await asyncio.wait_for(self._event.wait(), timeout=timeout)
            notified = True
        except TimeoutError:
            return
        finally:
            if notified:
                self._event.clear()


_job_signal = WorkflowJobSignal()


def notify_workflow_jobs() -> None:
    _job_signal.notify()


class WorkflowWorker:
    """等待入队信号并执行 workflow_jobs 中的 assistant message 任务。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        storage: ObjectStorage | None = None,
        idle_scan_interval: float = 0.0,
        recovery_scan_on_start: bool = True,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage or get_storage_client()
        self._idle_scan_interval = idle_scan_interval
        self._recovery_scan_on_start = recovery_scan_on_start

    async def run_forever(self) -> None:
        if self._recovery_scan_on_start:
            await self.drain_ready_jobs()

        while True:
            try:
                await _job_signal.wait(timeout=self._idle_timeout())
                await self.drain_ready_jobs()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("workflow worker loop failed")
                await asyncio.sleep(1)

    async def claim_and_run_once(self) -> bool:
        async with self._session_factory() as db:
            job_id = await self._claim_next_job(db)

        if job_id is None:
            return False

        async with self._session_factory() as db:
            await self._run_job(db, job_id)
        return True

    async def drain_ready_jobs(self) -> int:
        ran_count = 0
        while await self.claim_and_run_once():
            ran_count += 1
        return ran_count

    def _idle_timeout(self) -> float | None:
        if self._idle_scan_interval <= 0:
            return None
        return self._idle_scan_interval

    async def _claim_next_job(self, db: AsyncSession) -> uuid.UUID | None:
        job = await db.scalar(
            select(WorkflowJobModel)
            .where(WorkflowJobModel.status.in_(_CLAIMABLE_JOB_STATUSES))
            .order_by(WorkflowJobModel.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None

        now = datetime.now(UTC)
        job.status = "running"
        job.started_at = now
        job.finished_at = None
        job.error = None

        message = await db.get(MessageModel, job.message_id)
        if message is not None and message.status != "cancelled":
            message.status = "running"
            message.started_at = message.started_at or now
            message.finished_at = None
            message.error_summary = None

        await db.commit()
        return job.id

    async def _run_job(self, db: AsyncSession, job_id: uuid.UUID) -> None:
        job = await db.get(WorkflowJobModel, job_id)
        if job is None:
            logger.warning("workflow job disappeared before run: %s", job_id)
            return

        message = await db.get(MessageModel, job.message_id)
        if message is None:
            await self._mark_job_failed(db, job, "assistant message not found")
            return
        if message.status == "cancelled":
            await self._mark_job_cancelled(db, job)
            return

        session = await db.get(SessionModel, job.session_id)
        if session is None:
            await self._mark_job_failed(db, job, "session not found")
            return

        publisher = DbEventPublisher(
            db,
            session_id=session.id,
            message_id=message.id,
            job_id=job.id,
        )

        try:
            state = await self._build_state(
                db=db,
                session=session,
                message=message,
                job=job,
                publisher=publisher,
            )
            workflow = get_workflow()
            final_state = cast(dict[str, Any], await workflow.ainvoke(state))
            await self._postprocess_success(db, final_state, session, message, publisher)
        except Exception as exc:
            logger.exception("workflow job failed: %s", job_id)
            await publisher.fail(str(exc), source="system")

    async def _build_state(
        self,
        *,
        db: AsyncSession,
        session: SessionModel,
        message: MessageModel,
        job: WorkflowJobModel,
        publisher: DbEventPublisher,
    ) -> AgentState:
        config = await db.scalar(select(ConfigModel).where(ConfigModel.user_id == session.user_id))
        if config is None or config.llm_config is None:
            raise RuntimeError("尚未配置 LLM，请先完成模型配置")

        llm_config = config.llm_config
        agent_config = config.agent_config or dict(_DEFAULT_AGENT_CONFIG)
        capabilities = LLMBuilder.detect_capabilities(llm_config)
        user_message = await self._load_user_message(db, message)
        history_messages = await self._load_history_messages(db, session.id, message.sequence)
        attachments = await self._load_attachment_contexts(db, message)

        sandbox_manager = SandboxSessionManager(db=db, storage=self._storage)
        upload_service = UploadService(db=db, storage=self._storage)

        return AgentState(
            user_input=user_message.content or "",
            session_id=session.id,
            message_id=message.id,
            job_id=job.id,
            user_id=session.user_id,
            attachments=attachments,
            plan_steps=[],
            current_step_index=0,
            replan_count=0,
            messages=cast(list[Any], history_messages),
            step_results=[],
            sandbox_id=None,
            sandbox_client=None,
            sandbox_root="/home/user",
            sandbox_manager=sandbox_manager,
            storage=self._storage,
            upload_service=upload_service,
            message_status="running",
            preview_urls=[],
            final_answer=None,
            event_publisher=publisher,
            llm_config=llm_config,
            agent_config=agent_config,
            multimodal_enabled=capabilities.multimodal,
            current_error=None,
        )

    async def _postprocess_success(
        self,
        db: AsyncSession,
        final_state: dict[str, Any],
        session: SessionModel,
        message: MessageModel,
        publisher: DbEventPublisher,
    ) -> None:
        refreshed_message = await db.get(MessageModel, message.id)
        if refreshed_message is not None and refreshed_message.status == "cancelled":
            return

        sandbox_client = final_state.get("sandbox_client")
        if sandbox_client is not None:
            try:
                await SandboxSessionManager(db=db, storage=self._storage).save_snapshot(
                    session.id,
                    sandbox_client,
                    message.id,
                )
            except Exception:
                logger.exception("failed to save sandbox snapshot for message %s", message.id)

        sandbox_attachments = (
            await db.execute(
                select(AttachmentModel)
                .where(
                    AttachmentModel.message_id == message.id,
                    AttachmentModel.source == "sandbox",
                )
                .order_by(AttachmentModel.created_at)
            )
        ).scalars().all()
        if sandbox_attachments:
            await publisher.publish(
                {
                    "type": "attachments_uploaded",
                    "files": [
                        {
                            "id": str(attachment.id),
                            "file_name": attachment.file_name,
                            "url": attachment.storage_url,
                            "size": attachment.file_size,
                            "source": attachment.source,
                        }
                        for attachment in sandbox_attachments
                    ],
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                status="completed",
                source="system",
                display_text=f"已上传 {len(sandbox_attachments)} 个沙箱产物",
            )

        final_status = final_state.get("message_status")
        if final_status not in _TERMINAL_MESSAGE_STATUSES:
            await publisher.publish(
                {
                    "type": "completed",
                    "final_answer": final_state.get("final_answer") or "",
                    "preview_urls": final_state.get("preview_urls") or [],
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                status="completed",
                source="assistant",
                display_text=(final_state.get("final_answer") or "")[:200] or None,
            )

    async def _load_user_message(
        self,
        db: AsyncSession,
        assistant_message: MessageModel,
    ) -> MessageModel:
        if assistant_message.reply_to_message_id is None:
            raise RuntimeError("assistant message missing reply_to_message_id")
        user_message = await db.get(MessageModel, assistant_message.reply_to_message_id)
        if user_message is None:
            raise RuntimeError("user message not found")
        return user_message

    async def _load_history_messages(
        self,
        db: AsyncSession,
        session_id: uuid.UUID,
        before_sequence: int,
    ) -> list[BaseMessage]:
        rows = (
            await db.execute(
                select(MessageModel)
                .where(
                    MessageModel.session_id == session_id,
                    MessageModel.sequence < before_sequence,
                )
                .order_by(MessageModel.sequence)
            )
        ).scalars().all()
        messages: list[BaseMessage] = []
        for row in rows:
            if not row.content:
                continue
            if row.role == "user":
                messages.append(HumanMessage(content=row.content))
            elif row.role == "assistant":
                messages.append(AIMessage(content=row.content))
            elif row.role == "system":
                messages.append(SystemMessage(content=row.content))
        return messages

    async def _load_attachment_contexts(
        self,
        db: AsyncSession,
        assistant_message: MessageModel,
    ) -> list[AttachmentContext]:
        message_ids = [assistant_message.id]
        if assistant_message.reply_to_message_id is not None:
            message_ids.append(assistant_message.reply_to_message_id)

        attachments = (
            await db.execute(
                select(AttachmentModel)
                .where(AttachmentModel.message_id.in_(message_ids))
                .order_by(AttachmentModel.created_at)
            )
        ).scalars().all()

        return [
            AttachmentContext(
                id=str(attachment.id),
                file_name=attachment.file_name,
                mime_type=attachment.mime_type,
                storage_url=attachment.storage_url,
                storage_key=attachment.storage_key,
                source=cast(Any, attachment.source),
                content=None,
                summary=None,
                local_path=None,
            )
            for attachment in attachments
        ]

    async def _mark_job_failed(
        self,
        db: AsyncSession,
        job: WorkflowJobModel,
        error: str,
    ) -> None:
        job.status = "failed"
        job.finished_at = datetime.now(UTC)
        job.error = error
        await db.commit()

    async def _mark_job_cancelled(self, db: AsyncSession, job: WorkflowJobModel) -> None:
        job.status = "cancelled"
        job.finished_at = datetime.now(UTC)
        await db.commit()


async def workflow_worker_loop() -> None:
    settings = get_settings()
    worker = WorkflowWorker(
        get_postgres().session_factory,
        idle_scan_interval=settings.workflow_worker_idle_scan_interval,
        recovery_scan_on_start=settings.workflow_worker_recovery_scan_on_start,
    )
    await worker.run_forever()
