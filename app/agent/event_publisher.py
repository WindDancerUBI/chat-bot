from __future__ import annotations

from datetime import UTC, datetime
import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.state import MessageStatus, PlanStep
from app.lib.storage.redis import get_redis
from app.model import MessageModel, MessageStepModel, SessionModel, WorkflowJobModel
from app.service.message_event_store import MessageEventStore


class DbEventPublisher:
    def __init__(
        self,
        db: AsyncSession,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        job_id: uuid.UUID,
        event_store: MessageEventStore | None = None,
    ) -> None:
        self._db = db
        self._session_id = session_id
        self._message_id = message_id
        self._job_id = job_id
        redis_client = get_redis().client if get_redis().is_initialized else None
        self._event_store = event_store or MessageEventStore(
            db, redis_client=redis_client
        )

    async def publish(
        self,
        event: dict[str, Any],
        *,
        status: MessageStatus,
        step_index: int | None = None,
        source: str = "system",
        display_text: str | None = None,
    ) -> dict[str, Any]:
        event_type = str(event.get("type", "agent_note"))
        step = await self._get_step(step_index)
        message = await self._get_message()
        job = await self._get_job()

        payload = dict(event)
        payload.setdefault("message_id", str(self._message_id))
        if step_index is not None:
            payload.setdefault("step_index", step_index)

        stored_event = await self._event_store.append(
            message_id=self._message_id,
            step_id=step.id if step is not None else None,
            event_type=event_type,
            source=source,
            message_status=status,
            display_text=display_text,
            event_data=payload,
        )

        await self._apply_message_status(
            message, status, step_index=step_index, event=payload
        )
        self._apply_job_status(job, status, payload)
        await self._touch_session()
        if status in {"completed", "failed", "cancelled"}:
            await self._event_store.persist_stream_to_database(
                message_id=self._message_id
            )
        await self._db.commit()

        return {
            "id": str(stored_event.id),
            "sequence": stored_event.sequence,
            "type": event_type,
            "source": source,
            "message_status": status,
            "step_index": step_index,
            "display_text": display_text,
            "event_data": payload,
        }

    async def emit_answer_chunk(self, chunk: str) -> dict[str, Any]:
        return {
            "id": None,
            "sequence": None,
            "type": "answer_chunk",
            "source": "assistant",
            "message_status": "running",
            "step_index": None,
            "display_text": chunk,
            "event_data": {
                "type": "answer_chunk",
                "chunk": chunk,
                "message_id": str(self._message_id),
                "transient": True,
            },
            "transient": True,
        }

    async def replace_plan(self, steps: list[PlanStep]) -> list[dict[str, Any]]:
        await self._db.execute(
            delete(MessageStepModel).where(
                MessageStepModel.message_id == self._message_id
            )
        )

        created_steps: list[dict[str, Any]] = []
        for step in steps:
            model = MessageStepModel(
                message_id=self._message_id,
                step_index=step["index"],
                title=step["title"],
                description=step["description"],
                status=step["status"],
                result_summary=step["result_summary"],
            )
            self._db.add(model)
            created_steps.append(
                {
                    "step_index": step["index"],
                    "title": step["title"],
                    "description": step["description"],
                    "status": step["status"],
                }
            )

        message = await self._get_message()
        message.total_steps = len(steps)
        message.current_step_index = 1 if steps else None
        await self._touch_session()
        await self._db.commit()
        return created_steps

    async def sync_step(
        self,
        step: PlanStep,
        *,
        started: bool = False,
        completed: bool = False,
    ) -> dict[str, Any]:
        model = await self._get_step(step["index"])
        now = datetime.now(UTC)
        if model is None:
            model = MessageStepModel(
                message_id=self._message_id,
                step_index=step["index"],
                title=step["title"],
                description=step["description"],
                status=step["status"],
                result_summary=step["result_summary"],
            )
            self._db.add(model)
        else:
            model.title = step["title"]
            model.description = step["description"]
            model.status = step["status"]
            model.result_summary = step["result_summary"]

        if started and model.started_at is None:
            model.started_at = now
        if completed:
            model.completed_at = now

        message = await self._get_message()
        message.current_step_index = step["index"]
        message.total_steps = max(message.total_steps or 0, step["index"])
        await self._touch_session()
        await self._db.commit()

        return {
            "step_index": model.step_index,
            "title": model.title,
            "description": model.description,
            "status": model.status,
            "result_summary": model.result_summary,
        }

    async def fail(
        self,
        message: str,
        *,
        step_index: int | None = None,
        source: str = "system",
    ) -> dict[str, Any]:
        return await self.publish(
            {"type": "error", "error": message},
            status="failed",
            step_index=step_index,
            source=source,
            display_text=message,
        )

    async def _get_message(self) -> MessageModel:
        message = await self._db.scalar(
            select(MessageModel).where(MessageModel.id == self._message_id)
        )
        if message is None:
            raise ValueError(f"message not found: {self._message_id}")
        return message

    async def _get_job(self) -> WorkflowJobModel:
        job = await self._db.scalar(
            select(WorkflowJobModel).where(WorkflowJobModel.id == self._job_id)
        )
        if job is None:
            raise ValueError(f"workflow job not found: {self._job_id}")
        return job

    async def _get_step(self, step_index: int | None) -> MessageStepModel | None:
        if step_index is None:
            return None
        return await self._db.scalar(
            select(MessageStepModel).where(
                MessageStepModel.message_id == self._message_id,
                MessageStepModel.step_index == step_index,
            )
        )

    async def _touch_session(self) -> None:
        session = await self._db.scalar(
            select(SessionModel).where(SessionModel.id == self._session_id)
        )
        if session is not None:
            session.last_message_at = datetime.now(UTC)

    async def _apply_message_status(
        self,
        message: MessageModel,
        status: MessageStatus,
        *,
        step_index: int | None,
        event: dict[str, Any],
    ) -> None:
        now = datetime.now(UTC)
        message.status = status
        if step_index is not None:
            message.current_step_index = step_index
        if status in {"planning", "running"} and message.started_at is None:
            message.started_at = now
        if status in {"completed", "failed", "cancelled"}:
            message.finished_at = now
        if status == "failed":
            message.error_summary = str(
                event.get("error") or event.get("message") or "执行失败"
            )
            message.content = event.get("final_answer") or message.content
        if status == "completed":
            message.content = event.get("final_answer") or message.content
            message.error_summary = None

    def _apply_job_status(
        self,
        job: WorkflowJobModel,
        status: MessageStatus,
        event: dict[str, Any],
    ) -> None:
        mapped_status = (
            status
            if status in {"queued", "running", "completed", "failed", "cancelled"}
            else "running"
        )
        now = datetime.now(UTC)
        job.status = mapped_status
        if mapped_status == "running" and job.started_at is None:
            job.started_at = now
        if mapped_status in {"completed", "failed", "cancelled"}:
            job.finished_at = now
        if mapped_status == "failed":
            job.error = str(event.get("error") or event.get("message") or "执行失败")
        elif mapped_status == "completed":
            job.error = None
