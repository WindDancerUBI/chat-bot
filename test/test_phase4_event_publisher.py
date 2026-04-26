from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.agent.event_publisher import DbEventPublisher
from app.lib.config.settings import get_settings
from app.model import MessageEventModel, MessageModel, MessageStepModel, SessionModel, UserModel, WorkflowJobModel
from test.load_env_file import _load_env_file
from test.phase4_helpers import make_plan_step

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


@pytest_asyncio.fixture
async def publisher_bundle(db_session: AsyncSession):
    user = UserModel(
        name=f"u_{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        email_verified=True,
        password="secret",
    )
    db_session.add(user)
    await db_session.flush()

    session_record = SessionModel(
        user_id=user.id,
        title="phase4 event test",
    )
    db_session.add(session_record)
    await db_session.flush()

    message = MessageModel(
        session_id=session_record.id,
        sequence=1,
        role="assistant",
        content=None,
        status="queued",
    )
    db_session.add(message)
    await db_session.flush()

    workflow_job = WorkflowJobModel(
        session_id=session_record.id,
        message_id=message.id,
        status="queued",
    )
    db_session.add(workflow_job)
    await db_session.commit()

    publisher = DbEventPublisher(
        db_session,
        session_id=session_record.id,
        message_id=message.id,
        job_id=workflow_job.id,
    )
    return {
        "db": db_session,
        "user": user,
        "session": session_record,
        "message": message,
        "job": workflow_job,
        "publisher": publisher,
    }


@pytest.mark.asyncio
async def test_publish_persists_event_and_updates_message_job_models(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]
    workflow_job: WorkflowJobModel = publisher_bundle["job"]
    session_record: SessionModel = publisher_bundle["session"]

    step = MessageStepModel(
        message_id=message.id,
        step_index=2,
        title="启动预览",
        description="执行 npm run dev",
        status="pending",
        result_summary=None,
    )
    db_session.add(step)
    await db_session.commit()

    result = await publisher.publish(
        {"type": "step_completed", "result_summary": "已完成", "final_answer": "done"},
        status="completed",
        step_index=2,
        source="executor",
        display_text="已完成",
    )

    assert result["sequence"] == 1
    assert result["type"] == "step_completed"

    stored_event = await db_session.scalar(
        select(MessageEventModel).where(MessageEventModel.message_id == message.id)
    )
    assert stored_event is not None
    assert stored_event.step_id == step.id
    assert stored_event.source == "executor"
    assert stored_event.message_status == "completed"

    refreshed_message = await db_session.get(MessageModel, message.id)
    refreshed_job = await db_session.get(WorkflowJobModel, workflow_job.id)
    refreshed_session = await db_session.get(SessionModel, session_record.id)
    assert refreshed_message is not None
    assert refreshed_job is not None
    assert refreshed_session is not None
    assert refreshed_message.status == "completed"
    assert refreshed_message.current_step_index == 2
    assert refreshed_message.finished_at is not None
    assert refreshed_message.content == "done"
    assert refreshed_job.status == "completed"
    assert refreshed_job.finished_at is not None
    assert refreshed_session.last_message_at is not None


@pytest.mark.asyncio
async def test_replace_plan_recreates_message_steps_and_updates_message(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]

    old_step = MessageStepModel(
        message_id=message.id,
        step_index=1,
        title="旧步骤",
        description="旧描述",
        status="pending",
        result_summary=None,
    )
    db_session.add(old_step)
    await db_session.commit()

    steps = [
        make_plan_step(1, "创建项目", title="初始化项目"),
        make_plan_step(2, "启动预览", title="启动预览"),
    ]
    result = await publisher.replace_plan(steps)

    assert len(result) == 2
    stored_steps = (
        await db_session.execute(
            select(MessageStepModel)
            .where(MessageStepModel.message_id == message.id)
            .order_by(MessageStepModel.step_index)
        )
    ).scalars().all()
    assert len(stored_steps) == 2
    assert stored_steps[0].title == "初始化项目"
    assert stored_steps[1].description == "启动预览"

    refreshed_message = await db_session.get(MessageModel, message.id)
    assert refreshed_message is not None
    assert refreshed_message.total_steps == 2
    assert refreshed_message.current_step_index == 1


@pytest.mark.asyncio
async def test_sync_step_updates_existing_step_and_message(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]

    existing_step = MessageStepModel(
        message_id=message.id,
        step_index=2,
        title="旧标题",
        description="旧描述",
        status="pending",
        result_summary=None,
    )
    db_session.add(existing_step)
    await db_session.commit()

    result = await publisher.sync_step(
        make_plan_step(2, "新描述", title="新标题", status="completed", result_summary="完成"),
        started=True,
        completed=True,
    )

    assert result["status"] == "completed"
    refreshed_step = await db_session.get(MessageStepModel, existing_step.id)
    refreshed_message = await db_session.get(MessageModel, message.id)
    assert refreshed_step is not None
    assert refreshed_message is not None
    assert refreshed_step.title == "新标题"
    assert refreshed_step.description == "新描述"
    assert refreshed_step.result_summary == "完成"
    assert refreshed_step.started_at is not None
    assert refreshed_step.completed_at is not None
    assert refreshed_message.current_step_index == 2
    assert refreshed_message.total_steps == 2


@pytest.mark.asyncio
async def test_emit_answer_chunk_returns_transient_event_without_persisting(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]

    result = await publisher.emit_answer_chunk("hello")

    assert result["type"] == "answer_chunk"
    assert result["message_status"] == "running"
    assert result["transient"] is True
    assert result["sequence"] is None
    event_count = await db_session.scalar(
        select(func.count()).select_from(MessageEventModel).where(
            MessageEventModel.message_id == message.id
        )
    )
    refreshed_message = await db_session.get(MessageModel, message.id)
    assert event_count == 0
    assert refreshed_message is not None
    assert refreshed_message.status == "queued"


@pytest.mark.asyncio
async def test_fail_persists_failed_event_and_error_summary(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]
    workflow_job: WorkflowJobModel = publisher_bundle["job"]

    step = MessageStepModel(
        message_id=message.id,
        step_index=3,
        title="安装依赖",
        description="执行 npm install",
        status="running",
        result_summary=None,
    )
    db_session.add(step)
    await db_session.commit()

    result = await publisher.fail("boom", step_index=3, source="tool")

    assert result["type"] == "error"
    assert result["message_status"] == "failed"
    refreshed_message = await db_session.get(MessageModel, message.id)
    refreshed_job = await db_session.get(WorkflowJobModel, workflow_job.id)
    assert refreshed_message is not None
    assert refreshed_job is not None
    assert refreshed_message.status == "failed"
    assert refreshed_message.error_summary == "boom"
    assert refreshed_message.finished_at is not None
    assert refreshed_job.status == "failed"
    assert refreshed_job.error == "boom"


@pytest.mark.asyncio
async def test_failed_summary_persists_final_answer_content(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]

    await publisher.publish(
        {"type": "failed", "final_answer": "任务失败：依赖安装失败", "error": "npm install failed"},
        status="failed",
        source="assistant",
        display_text="任务失败：依赖安装失败",
    )

    refreshed_message = await db_session.get(MessageModel, message.id)
    assert refreshed_message is not None
    assert refreshed_message.status == "failed"
    assert refreshed_message.content == "任务失败：依赖安装失败"
    assert refreshed_message.error_summary == "npm install failed"


@pytest.mark.asyncio
async def test_publish_increments_sequence_for_same_message(publisher_bundle) -> None:
    db_session: AsyncSession = publisher_bundle["db"]
    publisher: DbEventPublisher = publisher_bundle["publisher"]
    message: MessageModel = publisher_bundle["message"]

    await publisher.publish(
        {"type": "thinking", "message": "开始规划"},
        status="planning",
        source="planner",
        display_text="开始规划",
    )
    await publisher.publish(
        {"type": "tool_called", "tool_name": "run_shell"},
        status="running",
        source="tool",
        display_text="调用 run_shell",
    )

    events = (
        await db_session.execute(
            select(MessageEventModel)
            .where(MessageEventModel.message_id == message.id)
            .order_by(MessageEventModel.sequence)
        )
    ).scalars().all()

    assert [event.sequence for event in events] == [1, 2]
