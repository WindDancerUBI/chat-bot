from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.lib.config.settings import get_settings
from app.model import (
    AttachmentModel,
    MessageEventModel,
    MessageModel,
    MessageStepModel,
    SessionModel,
    UserModel,
    WorkflowJobModel,
)
from app.service.message_service import MessageService
from app.service.session_service import SessionService
from test.load_env_file import _load_env_file
from test.phase4_helpers import FakeSandboxManager, FakeStorage, FakeUploadService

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
async def db_session(db_engine) -> AsyncSession:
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


async def _create_user(db_session: AsyncSession) -> UserModel:
    user = UserModel(
        name=f"u_{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        email_verified=True,
        password="secret",
    )
    db_session.add(user)
    await db_session.flush()
    return user


def _make_session_service(db_session: AsyncSession) -> SessionService:
    return SessionService(
        db_session,
        storage=FakeStorage(),
        sandbox_manager=FakeSandboxManager(),
        upload_service=FakeUploadService(),
    )


@pytest.mark.asyncio
async def test_session_service_lists_gets_creates_and_deletes_sessions(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    old_session = SessionModel(
        user_id=user.id,
        title="旧会话",
        last_message_at=datetime.now(UTC) - timedelta(days=1),
    )
    active_session = SessionModel(
        user_id=user.id,
        title="运行中会话",
        last_message_at=datetime.now(UTC),
    )
    db_session.add_all([old_session, active_session])
    await db_session.flush()

    old_message = MessageModel(
        session_id=old_session.id,
        sequence=1,
        role="assistant",
        content="旧回复",
        status="completed",
    )
    active_message = MessageModel(
        session_id=active_session.id,
        sequence=1,
        role="assistant",
        content=None,
        status="queued",
    )
    db_session.add_all([old_message, active_message])
    await db_session.flush()
    db_session.add(
        WorkflowJobModel(
            session_id=active_session.id,
            message_id=active_message.id,
            status="queued",
        )
    )
    await db_session.commit()

    service = _make_session_service(db_session)
    session_list = await service.list_sessions(user.id)

    assert session_list.total == 2
    assert session_list.items[0].id == active_session.id
    assert session_list.items[0].status == "queued"
    assert session_list.items[1].last_message == "旧回复"

    detail = await service.get_session(session_id=old_session.id, user_id=user.id)
    assert detail.title == "旧会话"
    assert detail.status == "completed"

    created = await service.create_session(user_id=user.id, title="新空会话")
    assert created.title == "新空会话"
    assert created.status == "idle"

    await service.delete_session(session_id=created.id, user_id=user.id)
    deleted = await db_session.get(SessionModel, created.id)
    assert deleted is None


@pytest.mark.asyncio
async def test_message_service_returns_current_message_view(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    session = SessionModel(user_id=user.id, title="消息读取")
    db_session.add(session)
    await db_session.flush()

    user_message = MessageModel(
        session_id=session.id,
        sequence=1,
        role="user",
        content="生成网站",
        status="created",
    )
    assistant_message = MessageModel(
        session_id=session.id,
        sequence=2,
        role="assistant",
        content="已完成",
        status="completed",
    )
    db_session.add_all([user_message, assistant_message])
    await db_session.flush()
    assistant_message.reply_to_message_id = user_message.id

    step = MessageStepModel(
        message_id=assistant_message.id,
        step_index=1,
        title="启动预览",
        description="启动 Web 预览",
        status="completed",
        result_summary="preview ready",
    )
    upload_attachment = AttachmentModel(
        session_id=session.id,
        message_id=user_message.id,
        file_name="input.csv",
        file_size=12,
        mime_type="text/csv",
        storage_url="https://example.com/input.csv",
        storage_key="uploads/input.csv",
        source="upload",
    )
    sandbox_attachment = AttachmentModel(
        session_id=session.id,
        message_id=assistant_message.id,
        file_name="project.zip",
        file_size=128,
        mime_type="application/zip",
        storage_url="https://example.com/project.zip",
        storage_key="sandbox/project.zip",
        source="sandbox",
    )
    snapshot_attachment = AttachmentModel(
        session_id=session.id,
        message_id=None,
        file_name="snapshot.tar.gz",
        file_size=256,
        mime_type="application/gzip",
        storage_url="https://example.com/snapshot.tar.gz",
        storage_key="snapshots/snapshot.tar.gz",
        source="sandbox",
    )
    preview_event = MessageEventModel(
        message_id=assistant_message.id,
        event_type="preview_url",
        source="tool",
        message_status="running",
        display_text="预览已启动",
        event_data={
            "type": "preview_url",
            "url": "https://preview.example.com",
        },
        sequence=1,
    )
    completed_event = MessageEventModel(
        message_id=assistant_message.id,
        event_type="completed",
        source="assistant",
        message_status="completed",
        display_text="已完成",
        event_data={
            "type": "completed",
            "preview_urls": [
                "https://preview.example.com",
                "https://preview-2.example.com",
            ],
        },
        sequence=2,
    )
    db_session.add_all(
        [
            step,
            upload_attachment,
            sandbox_attachment,
            snapshot_attachment,
            preview_event,
            completed_event,
        ]
    )
    await db_session.commit()

    service = MessageService(db_session)
    messages = await service.list_messages(session_id=session.id, user_id=user.id)
    assistant_detail = await service.get_message_detail(
        session_id=session.id,
        message_id=assistant_message.id,
        user_id=user.id,
    )
    event_history = await service.list_message_events(
        session_id=session.id,
        message_id=assistant_message.id,
        user_id=user.id,
    )

    assert messages.total == 2
    assert messages.items[0].attachments[0].file_name == "input.csv"
    assert messages.items[1].plan_steps[0].description == "启动 Web 预览"
    assert [attachment.file_name for attachment in assistant_detail.attachments] == [
        "project.zip"
    ]
    assert assistant_detail.preview_urls == [
        "https://preview.example.com",
        "https://preview-2.example.com",
    ]
    assert event_history.events[0].type == "preview_url"

    snapshot = await db_session.scalar(
        select(AttachmentModel).where(AttachmentModel.id == snapshot_attachment.id)
    )
    assert snapshot is not None


@pytest.mark.asyncio
async def test_message_service_refreshes_session_preview_url(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    session = SessionModel(user_id=user.id, title="预览刷新")
    db_session.add(session)
    await db_session.flush()

    assistant_message = MessageModel(
        session_id=session.id,
        sequence=1,
        role="assistant",
        content="预览完成",
        status="completed",
    )
    db_session.add(assistant_message)
    await db_session.flush()

    preview_event = MessageEventModel(
        message_id=assistant_message.id,
        event_type="preview_url",
        source="tool",
        message_status="running",
        display_text="预览已启动",
        event_data={
            "type": "preview_url",
            "url": "https://preview-old.example.com",
        },
        sequence=1,
    )
    db_session.add(preview_event)
    await db_session.commit()

    sandbox_manager = FakeSandboxManager()
    sandbox_manager.refreshed_preview_url = "https://preview-new.example.com"
    service = MessageService(db_session, sandbox_manager=sandbox_manager)

    messages = await service.list_messages(session_id=session.id, user_id=user.id)
    detail = await service.get_message_detail(
        session_id=session.id,
        message_id=assistant_message.id,
        user_id=user.id,
    )

    assert sandbox_manager.preview_refresh_calls == [session.id, session.id]
    assert messages.items[0].preview_urls == [
        "https://preview-old.example.com",
        "https://preview-new.example.com",
    ]
    assert detail.preview_urls == [
        "https://preview-old.example.com",
        "https://preview-new.example.com",
    ]
