from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.lib.config.settings import get_settings
from app.model import (
    AttachmentModel,
    ConfigModel,
    MessageEventModel,
    MessageModel,
    MessageStepModel,
    SandboxSessionModel,
    SessionModel,
    UserModel,
    WorkflowJobModel,
)
from app.service.message_event_store import MessageEventStore
from app.service.session_service import SessionService
from test.load_env_file import _load_env_file
from test.phase4_helpers import (
    FakeRedisStreamClient,
    FakeSandboxManager,
    FakeStorage,
    FakeUploadService,
)

_load_env_file()
get_settings.cache_clear()


@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine(
        get_settings().sqlalchemy_database_uri,
        pool_pre_ping=True,
        poolclass=NullPool,
    )
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncIterator[AsyncSession]:
    async with db_engine.connect() as connection:
        outer_transaction = await connection.begin()
        session_factory = async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()
                await outer_transaction.rollback()


async def _create_user_with_config(db_session: AsyncSession) -> UserModel:
    user = UserModel(
        name=f"u_{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        email_verified=True,
        password="secret",
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        ConfigModel(
            user_id=user.id,
            llm_config={
                "base_url": "https://example.com/v1",
                "api_key": "test-key",
                "model_name": "gpt-4o-mini",
                "temperature": 0.2,
                "max_tokens": 1024,
            },
            agent_config={
                "max_iterations": 10,
                "max_retries": 3,
                "max_search_results": 5,
            },
        )
    )
    await db_session.flush()
    return user


def _make_service(db_session: AsyncSession) -> SessionService:
    return SessionService(
        db_session,
        storage=cast(Any, FakeStorage()),
        sandbox_manager=cast(Any, FakeSandboxManager()),
        upload_service=cast(Any, FakeUploadService()),
    )


def _make_stream_service(db_session: AsyncSession) -> SessionService:
    return SessionService(
        db_session,
        storage=cast(Any, FakeStorage()),
        sandbox_manager=cast(Any, FakeSandboxManager()),
        upload_service=cast(Any, FakeUploadService()),
        event_store=MessageEventStore(
            db_session,
            redis_client=cast(Any, FakeRedisStreamClient()),
        ),
    )


@pytest.mark.asyncio
async def test_create_message_job_creates_messages_job_and_queued_event(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifications: list[bool] = []
    monkeypatch.setattr(
        "app.service.session_service.notify_workflow_jobs",
        lambda: notifications.append(True),
    )

    user = await _create_user_with_config(db_session)
    session = SessionModel(user_id=user.id, title="phase5")
    db_session.add(session)
    await db_session.flush()
    attachment = AttachmentModel(
        session_id=session.id,
        file_name="notes.txt",
        file_size=5,
        mime_type="text/plain",
        storage_url="https://example.com/notes.txt",
        storage_key="uploads/notes.txt",
        source="upload",
    )
    db_session.add(attachment)
    await db_session.commit()

    result = await _make_service(db_session).create_message_job(
        session_id=session.id,
        user_id=user.id,
        message="请分析这个附件",
        attachment_ids=[attachment.id],
    )

    assert result.status == "queued"
    assert result.session_id == session.id
    assert result.events_url.endswith(f"/messages/{result.assistant_message_id}/events")
    assert notifications == [True]

    messages = (
        (
            await db_session.execute(
                select(MessageModel)
                .where(MessageModel.session_id == session.id)
                .order_by(MessageModel.sequence)
            )
        )
        .scalars()
        .all()
    )
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[1].reply_to_message_id == messages[0].id
    assert messages[1].status == "queued"

    refreshed_attachment = await db_session.get(AttachmentModel, attachment.id)
    assert refreshed_attachment is not None
    assert refreshed_attachment.message_id == messages[0].id

    job = await db_session.scalar(
        select(WorkflowJobModel).where(WorkflowJobModel.message_id == messages[1].id)
    )
    event = await db_session.scalar(
        select(MessageEventModel).where(MessageEventModel.message_id == messages[1].id)
    )
    assert job is not None
    assert job.status == "queued"
    assert event is not None
    assert event.sequence == 1
    assert event.event_type == "queued"


@pytest.mark.asyncio
async def test_retry_message_clears_old_execution_state_and_requeues(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifications: list[bool] = []
    monkeypatch.setattr(
        "app.service.session_service.notify_workflow_jobs",
        lambda: notifications.append(True),
    )

    user = await _create_user_with_config(db_session)
    session = SessionModel(user_id=user.id, title="phase5 retry")
    db_session.add(session)
    await db_session.flush()
    user_message = MessageModel(
        session_id=session.id,
        sequence=1,
        role="user",
        content="重试这个任务",
        status="created",
    )
    assistant_message = MessageModel(
        session_id=session.id,
        sequence=2,
        role="assistant",
        content="old answer",
        status="failed",
        error_summary="old error",
        finished_at=datetime.now(UTC),
    )
    db_session.add(user_message)
    db_session.add(assistant_message)
    await db_session.flush()
    assistant_message.reply_to_message_id = user_message.id

    job = WorkflowJobModel(
        session_id=session.id,
        message_id=assistant_message.id,
        status="failed",
        attempt=1,
        error="old error",
        finished_at=datetime.now(UTC),
    )
    step = MessageStepModel(
        message_id=assistant_message.id,
        step_index=1,
        title="旧步骤",
        description="旧描述",
        status="failed",
        result_summary="失败",
    )
    event = MessageEventModel(
        message_id=assistant_message.id,
        event_type="error",
        source="system",
        message_status="failed",
        display_text="old error",
        event_data={"type": "error", "error": "old error"},
        sequence=1,
    )
    sandbox_attachment = AttachmentModel(
        session_id=session.id,
        message_id=assistant_message.id,
        file_name="old.zip",
        file_size=10,
        mime_type="application/zip",
        storage_url="https://example.com/old.zip",
        storage_key="sandbox/old.zip",
        source="sandbox",
    )
    sandbox_session = SandboxSessionModel(
        session_id=session.id,
        preview_sandbox_id="preview-old",
        preview_url="https://preview-old.example.com",
        preview_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add_all([job, step, event, sandbox_attachment, sandbox_session])
    await db_session.commit()

    result = await _make_service(db_session).retry_message(
        session_id=session.id,
        message_id=assistant_message.id,
        user_id=user.id,
    )

    assert result.status == "queued"
    assert notifications == [True]
    refreshed_message = await db_session.get(MessageModel, assistant_message.id)
    refreshed_job = await db_session.get(WorkflowJobModel, job.id)
    refreshed_sandbox = await db_session.get(SandboxSessionModel, sandbox_session.id)
    assert refreshed_message is not None
    assert refreshed_job is not None
    assert refreshed_sandbox is not None
    assert refreshed_message.status == "queued"
    assert refreshed_message.content is None
    assert refreshed_message.error_summary is None
    assert refreshed_job.status == "queued"
    assert refreshed_job.attempt == 2
    assert refreshed_sandbox.preview_url is None

    step_count = await db_session.scalar(
        select(func.count())
        .select_from(MessageStepModel)
        .where(MessageStepModel.message_id == assistant_message.id)
    )
    sandbox_attachment_count = await db_session.scalar(
        select(func.count())
        .select_from(AttachmentModel)
        .where(
            AttachmentModel.message_id == assistant_message.id,
            AttachmentModel.source == "sandbox",
        )
    )
    events = (
        (
            await db_session.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id == assistant_message.id)
                .order_by(MessageEventModel.sequence)
            )
        )
        .scalars()
        .all()
    )
    assert step_count == 0
    assert sandbox_attachment_count == 0
    assert [(item.sequence, item.event_type) for item in events] == [(1, "queued")]


@pytest.mark.asyncio
async def test_running_events_stay_in_stream_until_terminal_flush(
    db_session: AsyncSession,
) -> None:
    user = await _create_user_with_config(db_session)
    session = SessionModel(user_id=user.id, title="stream events")
    db_session.add(session)
    await db_session.commit()

    service = _make_stream_service(db_session)
    accepted = await service.create_message_job(
        session_id=session.id,
        user_id=user.id,
        message="请实时执行",
    )

    queued_rows = (
        (
            await db_session.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id == accepted.assistant_message_id)
                .order_by(MessageEventModel.sequence)
            )
        )
        .scalars()
        .all()
    )
    assert queued_rows == []

    queued_history = await service.list_events(
        session_id=session.id,
        message_id=accepted.assistant_message_id,
        user_id=user.id,
    )
    assert [event.event_type for event in queued_history.events] == ["queued"]

    await service.publish_event(
        session_id=session.id,
        message_id=accepted.assistant_message_id,
        job_id=accepted.job_id,
        event={"type": "completed", "final_answer": "done"},
        status="completed",
        source="assistant",
        display_text="done",
    )

    persisted_rows = (
        (
            await db_session.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id == accepted.assistant_message_id)
                .order_by(MessageEventModel.sequence)
            )
        )
        .scalars()
        .all()
    )
    assert [(row.sequence, row.event_type) for row in persisted_rows] == [
        (1, "queued"),
        (2, "completed"),
    ]


@pytest.mark.asyncio
async def test_stream_events_ends_immediately_for_terminal_message_without_new_events(
    db_session: AsyncSession,
) -> None:
    user = await _create_user_with_config(db_session)
    session = SessionModel(user_id=user.id, title="terminal stream")
    db_session.add(session)
    await db_session.flush()
    user_message = MessageModel(
        session_id=session.id,
        sequence=1,
        role="user",
        content="你好",
        status="created",
    )
    assistant_message = MessageModel(
        session_id=session.id,
        sequence=2,
        role="assistant",
        content="已完成",
        status="completed",
        reply_to_message_id=user_message.id,
    )
    db_session.add_all([user_message, assistant_message])
    await db_session.commit()

    service = _make_stream_service(db_session)
    streamed_events: list[dict[str, Any]] = []
    async for event in service.stream_events(
        session_id=session.id,
        message_id=assistant_message.id,
        user_id=user.id,
        after_sequence=0,
    ):
        streamed_events.append(event)

    assert streamed_events == []
