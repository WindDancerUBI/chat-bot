from __future__ import annotations

from datetime import UTC, datetime
import uuid
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.event_publisher import DbEventPublisher
from app.agent.state import MessageStatus
from app.lib.handler.exception import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.lib.storage.object import get_storage_client
from app.lib.storage.object.base import ObjectStorage
from app.lib.storage.postgres import get_db_session
from app.model import (
    AttachmentModel,
    ConfigModel,
    MessageEventModel,
    MessageModel,
    MessageStepModel,
    SandboxSessionModel,
    SessionModel,
    WorkflowJobModel,
)
from app.sandbox.snapshot import SandboxSessionManager
from app.schema.session_schema import (
    CancelMessageResponseSchema,
    MessageEventsResponseSchema,
    RetryMessageAcceptedSchema,
    SendMessageAcceptedSchema,
    SessionListResponseSchema,
    SessionSchema,
)
from app.service.message_event_store import MessageEventStore, build_message_event_store
from app.service.upload_service import UploadService
from app.worker.workflow_worker import notify_workflow_jobs

_ACTIVE_JOB_STATUSES = ("queued", "running", "retrying")
_TERMINAL_MESSAGE_STATUSES = ("completed", "failed", "cancelled")
_DEFAULT_AGENT_CONFIG: dict[str, Any] = {
    "max_iterations": 10,
    "max_retries": 3,
    "max_search_results": 5,
}


class SessionService:
    """Session/message/job/event 的事务边界。"""

    def __init__(
        self,
        db: AsyncSession,
        *,
        storage: ObjectStorage,
        sandbox_manager: SandboxSessionManager,
        upload_service: UploadService,
        event_store: MessageEventStore | None = None,
    ) -> None:
        self._db = db
        self.storage = storage
        self.sandbox_manager = sandbox_manager
        self.upload_service = upload_service
        self._event_store = event_store or build_message_event_store(db)

    async def list_sessions(self, user_id: uuid.UUID) -> SessionListResponseSchema:
        sessions = (
            (
                await self._db.execute(
                    select(SessionModel)
                    .where(SessionModel.user_id == user_id)
                    .order_by(
                        desc(
                            func.coalesce(
                                SessionModel.last_message_at, SessionModel.updated_at
                            )
                        ),
                        desc(SessionModel.created_at),
                    )
                )
            )
            .scalars()
            .all()
        )

        items = [await self._build_session_schema(session) for session in sessions]
        return SessionListResponseSchema(items=items, total=len(items))

    async def get_session(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> SessionSchema:
        session = await self._require_session_access(
            session_id=session_id, user_id=user_id
        )
        return await self._build_session_schema(session)

    async def create_session(
        self,
        *,
        user_id: uuid.UUID,
        title: str | None = None,
    ) -> SessionSchema:
        normalized_title = title.strip() if title else None
        session = SessionModel(
            user_id=user_id,
            title=normalized_title or "新会话",
            last_message_at=datetime.now(UTC),
        )
        self._db.add(session)
        await self._db.commit()
        await self._db.refresh(session)
        return await self._build_session_schema(session)

    async def delete_session(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> None:
        session = await self._require_session_access(
            session_id=session_id, user_id=user_id
        )
        await self._db.delete(session)
        await self._db.commit()

    async def create_message_job(
        self,
        *,
        session_id: str | uuid.UUID,
        user_id: uuid.UUID,
        message: str,
        attachment_ids: list[uuid.UUID] | None = None,
    ) -> SendMessageAcceptedSchema:
        content = message.strip()
        if not content:
            raise BadRequestError("消息内容不能为空")

        await self._require_llm_config(user_id)

        session = await self._get_or_create_session(session_id, user_id, content)
        await self._assert_no_active_job(session.id)
        attachments = await self._load_attachments_for_send(
            session_id=session.id,
            attachment_ids=attachment_ids or [],
        )

        next_sequence = await self._next_message_sequence(session.id)
        now = datetime.now(UTC)

        user_message = MessageModel(
            session_id=session.id,
            sequence=next_sequence,
            role="user",
            content=content,
            status="created",
        )
        assistant_message = MessageModel(
            session_id=session.id,
            reply_to_message_id=user_message.id,
            sequence=next_sequence + 1,
            role="assistant",
            content=None,
            status="queued",
        )
        self._db.add(user_message)
        self._db.add(assistant_message)
        await self._db.flush()

        assistant_message.reply_to_message_id = user_message.id
        for attachment in attachments:
            attachment.message_id = user_message.id

        job = WorkflowJobModel(
            session_id=session.id,
            message_id=assistant_message.id,
            status="queued",
        )
        session.last_message_at = now
        self._db.add(job)
        await self._db.flush()

        await self._build_publisher(session.id, assistant_message.id, job.id).publish(
            {
                "type": "queued",
                "session_id": str(session.id),
                "message_id": str(assistant_message.id),
                "job_id": str(job.id),
                "timestamp": now.isoformat(),
            },
            status="queued",
            source="system",
            display_text="消息已入队",
        )
        notify_workflow_jobs()

        return SendMessageAcceptedSchema(
            session_id=session.id,
            user_message_id=user_message.id,
            assistant_message_id=assistant_message.id,
            job_id=job.id,
            status="queued",
            events_url=self._events_url(session.id, assistant_message.id),
            stream_url=self._stream_url(session.id, assistant_message.id),
        )

    async def publish_event(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        job_id: uuid.UUID,
        event: dict[str, Any],
        status: MessageStatus,
        step_index: int | None = None,
        source: str = "system",
        display_text: str | None = None,
    ) -> dict[str, Any]:
        return await self._build_publisher(session_id, message_id, job_id).publish(
            event,
            status=status,
            step_index=step_index,
            source=source,
            display_text=display_text,
        )

    async def retry_message(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> RetryMessageAcceptedSchema:
        session, message = await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )
        if message.role != "assistant":
            raise BadRequestError("只能重试 assistant 消息")
        if message.status not in {"failed", "cancelled"}:
            raise BadRequestError("只有 failed 或 cancelled 状态的消息可以重试")

        await self._assert_no_active_job(session.id)
        job = await self._get_or_create_job(session.id, message.id)

        await self._clear_message_execution_state(message.id)
        await self._clear_preview_state(session.id)

        message.content = None
        message.status = "queued"
        message.current_step_index = None
        message.total_steps = None
        message.error_summary = None
        message.started_at = None
        message.finished_at = None
        message.updated_at = datetime.now(UTC)

        job.status = "queued"
        job.attempt = (job.attempt or 0) + 1
        job.started_at = None
        job.finished_at = None
        job.error = None
        job.updated_at = datetime.now(UTC)
        await self._db.flush()

        await self._build_publisher(session.id, message.id, job.id).publish(
            {
                "type": "queued",
                "session_id": str(session.id),
                "message_id": str(message.id),
                "job_id": str(job.id),
                "retry": True,
                "attempt": job.attempt,
                "timestamp": datetime.now(UTC).isoformat(),
            },
            status="queued",
            source="system",
            display_text="消息已重新入队",
        )
        notify_workflow_jobs()

        return RetryMessageAcceptedSchema(
            session_id=session.id,
            assistant_message_id=message.id,
            job_id=job.id,
            status="queued",
            events_url=self._events_url(session.id, message.id),
            stream_url=self._stream_url(session.id, message.id),
        )

    async def cancel_message(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> CancelMessageResponseSchema:
        session, message = await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )
        if message.role != "assistant":
            raise BadRequestError("只能取消 assistant 消息")
        if message.status not in {"queued", "planning", "running"}:
            raise BadRequestError("只能取消 queued、planning 或 running 状态的消息")

        job = await self._get_or_create_job(session.id, message.id)
        await self._build_publisher(session.id, message.id, job.id).publish(
            {
                "type": "cancelled",
                "session_id": str(session.id),
                "message_id": str(message.id),
                "job_id": str(job.id),
                "timestamp": datetime.now(UTC).isoformat(),
            },
            status="cancelled",
            source="system",
            display_text="消息已取消",
        )
        return CancelMessageResponseSchema(
            session_id=session.id,
            assistant_message_id=message.id,
            status="cancelled",
        )

    async def list_events(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> MessageEventsResponseSchema:
        await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )
        batch = await self._event_store.list_events(
            message_id=message_id, after_sequence=0
        )
        return MessageEventsResponseSchema(
            message_id=message_id,
            events=[self._event_store.to_schema(row) for row in batch.events],
        )

    async def list_events_since(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
        after_sequence: int = 0,
    ) -> list[dict[str, Any]]:
        await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )
        batch = await self._event_store.list_events(
            message_id=message_id,
            after_sequence=after_sequence,
        )
        return [
            self._event_store.to_schema(row).model_dump(mode="json")
            for row in batch.events
        ]

    async def stream_events(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
        after_sequence: int = 0,
    ):
        await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )

        last_sequence = after_sequence
        initial_batch = await self._event_store.list_events(
            message_id=message_id,
            after_sequence=after_sequence,
        )
        last_stream_id = initial_batch.last_stream_id

        for event in initial_batch.events:
            last_sequence = event.sequence
            yield self._event_store.to_schema(event).model_dump(mode="json")

        if (
            initial_batch.events
            and initial_batch.events[-1].message_status in _TERMINAL_MESSAGE_STATUSES
        ):
            return
        if not initial_batch.events and await self.is_message_terminal(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        ):
            return

        if not self._event_store.supports_live_stream:
            while True:
                rows = await self.list_events_since(
                    session_id=session_id,
                    message_id=message_id,
                    user_id=user_id,
                    after_sequence=last_sequence,
                )
                for row in rows:
                    last_sequence = int(row["sequence"])
                    yield row

                if not rows and await self.is_message_terminal(
                    session_id=session_id,
                    message_id=message_id,
                    user_id=user_id,
                ):
                    break
                yield {"__keepalive__": True}
            return

        while True:
            live_batch = await self._event_store.wait_for_stream_events(
                message_id=message_id,
                last_stream_id=last_stream_id,
            )
            last_stream_id = live_batch.last_stream_id

            if not live_batch.events:
                if await self.is_message_terminal(
                    session_id=session_id,
                    message_id=message_id,
                    user_id=user_id,
                ):
                    break
                yield {"__keepalive__": True}
                continue

            for event in live_batch.events:
                if event.sequence <= last_sequence:
                    continue
                last_sequence = event.sequence
                yield self._event_store.to_schema(event).model_dump(mode="json")

            if live_batch.events[-1].message_status in _TERMINAL_MESSAGE_STATUSES:
                break

    async def is_message_terminal(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> bool:
        _, message = await self._require_message_access(
            session_id=session_id,
            message_id=message_id,
            user_id=user_id,
        )
        await self._db.refresh(message)
        return message.status in _TERMINAL_MESSAGE_STATUSES

    async def load_user_config_bundle(
        self,
        user_id: uuid.UUID,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        config = await self._require_llm_config(user_id)
        return config.llm_config or {}, config.agent_config or dict(
            _DEFAULT_AGENT_CONFIG
        )

    async def _require_llm_config(self, user_id: uuid.UUID) -> ConfigModel:
        config = await self._db.scalar(
            select(ConfigModel).where(ConfigModel.user_id == user_id)
        )
        if config is None or config.llm_config is None:
            raise BadRequestError("尚未配置 LLM，请先完成模型配置")
        return config

    async def _require_session_access(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> SessionModel:
        session = await self._db.scalar(
            select(SessionModel).where(SessionModel.id == session_id)
        )
        if session is None:
            raise NotFoundError("会话不存在")
        if session.user_id != user_id:
            raise ForbiddenError("无权访问该会话")
        return session

    async def _get_or_create_session(
        self,
        session_id: str | uuid.UUID,
        user_id: uuid.UUID,
        message: str,
    ) -> SessionModel:
        if str(session_id) == "new":
            session = SessionModel(
                user_id=user_id,
                title=self._make_session_title(message),
                last_message_at=datetime.now(UTC),
            )
            self._db.add(session)
            await self._db.flush()
            return session

        parsed_session_id = self._parse_uuid(session_id, "session_id")
        session = await self._db.scalar(
            select(SessionModel).where(SessionModel.id == parsed_session_id)
        )
        if session is None:
            raise NotFoundError("会话不存在")
        if session.user_id != user_id:
            raise ForbiddenError("无权访问该会话")
        if not session.title:
            session.title = self._make_session_title(message)
        return session

    async def _require_message_access(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> tuple[SessionModel, MessageModel]:
        session = await self._db.scalar(
            select(SessionModel).where(SessionModel.id == session_id)
        )
        if session is None:
            raise NotFoundError("会话不存在")
        if session.user_id != user_id:
            raise ForbiddenError("无权访问该会话")

        message = await self._db.scalar(
            select(MessageModel).where(
                MessageModel.id == message_id,
                MessageModel.session_id == session_id,
            )
        )
        if message is None:
            raise NotFoundError("消息不存在")
        return session, message

    async def _assert_no_active_job(self, session_id: uuid.UUID) -> None:
        active_job_id = await self._db.scalar(
            select(WorkflowJobModel.id)
            .where(
                WorkflowJobModel.session_id == session_id,
                WorkflowJobModel.status.in_(_ACTIVE_JOB_STATUSES),
            )
            .limit(1)
        )
        if active_job_id is not None:
            raise ConflictError("当前会话已有任务正在执行，请等待完成后再发送")

    async def _build_session_schema(self, session: SessionModel) -> SessionSchema:
        active_job = await self._db.scalar(
            select(WorkflowJobModel)
            .where(
                WorkflowJobModel.session_id == session.id,
                WorkflowJobModel.status.in_(_ACTIVE_JOB_STATUSES),
            )
            .order_by(WorkflowJobModel.created_at.desc())
            .limit(1)
        )
        latest_message = await self._db.scalar(
            select(MessageModel)
            .where(MessageModel.session_id == session.id)
            .order_by(MessageModel.sequence.desc())
            .limit(1)
        )

        status = "idle"
        if active_job is not None:
            status = active_job.status
        elif latest_message is not None:
            status = latest_message.status

        return SessionSchema(
            id=session.id,
            title=session.title,
            status=status,
            last_message=latest_message.content if latest_message is not None else None,
            created_at=session.created_at,
            updated_at=session.updated_at,
        )

    async def _load_attachments_for_send(
        self,
        *,
        session_id: uuid.UUID,
        attachment_ids: list[uuid.UUID],
    ) -> list[AttachmentModel]:
        if not attachment_ids:
            return []

        unique_ids = list(dict.fromkeys(attachment_ids))
        rows = (
            (
                await self._db.execute(
                    select(AttachmentModel).where(AttachmentModel.id.in_(unique_ids))
                )
            )
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in rows}
        missing_ids = [
            attachment_id for attachment_id in unique_ids if attachment_id not in by_id
        ]
        if missing_ids:
            raise NotFoundError("部分附件不存在")

        attachments = [by_id[attachment_id] for attachment_id in unique_ids]
        for attachment in attachments:
            if attachment.session_id != session_id:
                raise ForbiddenError("附件不属于当前会话")
            if attachment.source != "upload":
                raise BadRequestError("只能发送用户上传的附件")
            if attachment.message_id is not None:
                raise BadRequestError("附件已绑定到消息，不能重复发送")
        return attachments

    async def _next_message_sequence(self, session_id: uuid.UUID) -> int:
        current = await self._db.scalar(
            select(func.max(MessageModel.sequence)).where(
                MessageModel.session_id == session_id
            )
        )
        return int(current or 0) + 1

    async def _get_or_create_job(
        self,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
    ) -> WorkflowJobModel:
        job = await self._db.scalar(
            select(WorkflowJobModel).where(WorkflowJobModel.message_id == message_id)
        )
        if job is not None:
            return job
        job = WorkflowJobModel(
            session_id=session_id,
            message_id=message_id,
            status="queued",
        )
        self._db.add(job)
        await self._db.flush()
        return job

    async def _clear_message_execution_state(self, message_id: uuid.UUID) -> None:
        await self._db.execute(
            delete(MessageStepModel).where(MessageStepModel.message_id == message_id)
        )
        await self._db.execute(
            delete(MessageEventModel).where(MessageEventModel.message_id == message_id)
        )
        await self._db.execute(
            delete(AttachmentModel).where(
                AttachmentModel.message_id == message_id,
                AttachmentModel.source == "sandbox",
            )
        )
        await self._event_store.clear(message_id=message_id)

    async def _clear_preview_state(self, session_id: uuid.UUID) -> None:
        sandbox_session = await self._db.scalar(
            select(SandboxSessionModel).where(
                SandboxSessionModel.session_id == session_id
            )
        )
        if sandbox_session is None:
            return
        sandbox_session.preview_sandbox_id = None
        sandbox_session.preview_url = None
        sandbox_session.preview_expires_at = None

    def _build_publisher(
        self,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> DbEventPublisher:
        return DbEventPublisher(
            self._db,
            session_id=session_id,
            message_id=message_id,
            job_id=job_id,
            event_store=self._event_store,
        )

    @staticmethod
    def _parse_uuid(value: str | uuid.UUID, field_name: str) -> uuid.UUID:
        if isinstance(value, uuid.UUID):
            return value
        try:
            return uuid.UUID(value)
        except ValueError:
            raise BadRequestError(f"{field_name} 不是合法 UUID")

    @staticmethod
    def _make_session_title(message: str) -> str:
        compact = " ".join(message.split())
        return compact[:30] or "新会话"

    @staticmethod
    def _events_url(session_id: uuid.UUID, message_id: uuid.UUID) -> str:
        return f"/api/sessions/{session_id}/messages/{message_id}/events"

    @classmethod
    def _stream_url(cls, session_id: uuid.UUID, message_id: uuid.UUID) -> str:
        return f"{cls._events_url(session_id, message_id)}/stream?after_sequence=0"


def get_session_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> SessionService:
    storage = get_storage_client()
    return SessionService(
        db=db,
        storage=storage,
        sandbox_manager=SandboxSessionManager(db=db, storage=storage),
        upload_service=UploadService(db=db, storage=storage),
    )
