from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.handler.exception import ForbiddenError, NotFoundError
from app.lib.storage.postgres import get_db_session
from app.model import (
    AttachmentModel,
    MessageEventModel,
    MessageModel,
    MessageStepModel,
    SessionModel,
)
from app.schema.attachment_schema import AttachmentSchema
from app.schema.session_schema import (
    MessageDetailSchema,
    MessageEventSchema,
    MessageEventsResponseSchema,
    MessageListResponseSchema,
    PlanStepSchema,
)


class MessageService:
    """会话消息读取服务，返回当前有效执行视图。"""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_messages(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> MessageListResponseSchema:
        await self._require_session_access(session_id=session_id, user_id=user_id)
        messages = (
            await self._db.execute(
                select(MessageModel)
                .where(MessageModel.session_id == session_id)
                .order_by(MessageModel.sequence)
            )
        ).scalars().all()

        message_ids = [message.id for message in messages]
        steps_by_message = await self._load_steps(message_ids)
        attachments_by_message = await self._load_attachments(message_ids)
        preview_urls_by_message = await self._load_preview_urls(message_ids)

        items = [
            self._build_message_detail(
                message,
                steps=steps_by_message.get(message.id, []),
                attachments=attachments_by_message.get(message.id, []),
                preview_urls=preview_urls_by_message.get(message.id, []),
            )
            for message in messages
        ]
        return MessageListResponseSchema(items=items, total=len(items))

    async def get_message_detail(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> MessageDetailSchema:
        await self._require_session_access(session_id=session_id, user_id=user_id)
        message = await self._require_message(session_id=session_id, message_id=message_id)
        return self._build_message_detail(
            message,
            steps=(await self._load_steps([message.id])).get(message.id, []),
            attachments=(await self._load_attachments([message.id])).get(message.id, []),
            preview_urls=(await self._load_preview_urls([message.id])).get(message.id, []),
        )

    async def list_message_events(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> MessageEventsResponseSchema:
        await self._require_session_access(session_id=session_id, user_id=user_id)
        await self._require_message(session_id=session_id, message_id=message_id)
        events = (
            await self._db.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id == message_id)
                .order_by(MessageEventModel.sequence)
            )
        ).scalars().all()
        return MessageEventsResponseSchema(
            message_id=message_id,
            events=[self._serialize_event(event) for event in events],
        )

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

    async def _require_message(
        self,
        *,
        session_id: uuid.UUID,
        message_id: uuid.UUID,
    ) -> MessageModel:
        message = await self._db.scalar(
            select(MessageModel).where(
                MessageModel.id == message_id,
                MessageModel.session_id == session_id,
            )
        )
        if message is None:
            raise NotFoundError("消息不存在")
        return message

    async def _load_steps(
        self,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[PlanStepSchema]]:
        if not message_ids:
            return {}

        steps = (
            await self._db.execute(
                select(MessageStepModel)
                .where(MessageStepModel.message_id.in_(message_ids))
                .order_by(MessageStepModel.message_id, MessageStepModel.step_index)
            )
        ).scalars().all()

        grouped: dict[uuid.UUID, list[PlanStepSchema]] = {}
        for step in steps:
            grouped.setdefault(step.message_id, []).append(
                PlanStepSchema(
                    index=step.step_index,
                    title=step.title,
                    description=step.description,
                    status=step.status,
                    result_summary=step.result_summary,
                )
            )
        return grouped

    async def _load_attachments(
        self,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[AttachmentSchema]]:
        if not message_ids:
            return {}

        attachments = (
            await self._db.execute(
                select(AttachmentModel)
                .where(AttachmentModel.message_id.in_(message_ids))
                .order_by(AttachmentModel.message_id, AttachmentModel.created_at)
            )
        ).scalars().all()

        grouped: dict[uuid.UUID, list[AttachmentSchema]] = {}
        for attachment in attachments:
            if attachment.message_id is None:
                continue
            grouped.setdefault(attachment.message_id, []).append(
                AttachmentSchema.model_validate(attachment)
            )
        return grouped

    async def _load_preview_urls(
        self,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[str]]:
        if not message_ids:
            return {}

        events = (
            await self._db.execute(
                select(MessageEventModel)
                .where(MessageEventModel.message_id.in_(message_ids))
                .order_by(MessageEventModel.message_id, MessageEventModel.sequence)
            )
        ).scalars().all()

        grouped: dict[uuid.UUID, list[str]] = {}
        seen: dict[uuid.UUID, set[str]] = {}
        for event in events:
            urls = self._extract_preview_urls(event.event_data)
            if not urls:
                continue
            message_urls = grouped.setdefault(event.message_id, [])
            message_seen = seen.setdefault(event.message_id, set())
            for url in urls:
                if url in message_seen:
                    continue
                message_seen.add(url)
                message_urls.append(url)
        return grouped

    @staticmethod
    def _build_message_detail(
        message: MessageModel,
        *,
        steps: list[PlanStepSchema],
        attachments: list[AttachmentSchema],
        preview_urls: list[str],
    ) -> MessageDetailSchema:
        return MessageDetailSchema(
            id=message.id,
            session_id=message.session_id,
            role=message.role,
            content=message.content,
            status=message.status,
            plan_steps=steps,
            attachments=attachments,
            preview_urls=preview_urls,
            created_at=message.created_at,
            updated_at=message.updated_at,
        )

    @staticmethod
    def _extract_preview_urls(event_data: dict[str, Any]) -> list[str]:
        urls: list[str] = []

        direct_url = event_data.get("url")
        if isinstance(direct_url, str):
            urls.append(direct_url)

        preview_urls = event_data.get("preview_urls")
        if isinstance(preview_urls, list):
            urls.extend(url for url in preview_urls if isinstance(url, str))

        result = event_data.get("result")
        if isinstance(result, dict):
            result_url = result.get("url")
            if isinstance(result_url, str):
                urls.append(result_url)
            result_preview_urls = result.get("preview_urls")
            if isinstance(result_preview_urls, list):
                urls.extend(url for url in result_preview_urls if isinstance(url, str))

        return [url for url in urls if url.startswith(("http://", "https://"))]

    @staticmethod
    def _serialize_event(event: MessageEventModel) -> MessageEventSchema:
        event_data = dict(event.event_data)
        event_type = event.event_type
        event_data.setdefault("type", event_type)
        event_data.setdefault("sequence", event.sequence)
        event_data.setdefault("status", event.message_status)
        event_data.setdefault("timestamp", event.created_at.isoformat())

        return MessageEventSchema(
            id=event.id,
            message_id=event.message_id,
            step_id=event.step_id,
            sequence=event.sequence,
            type=str(event_data.get("type") or event_type),
            event_type=event_type,
            source=event.source,
            status=event.message_status,
            message_status=event.message_status,
            display_text=event.display_text,
            event_data=event_data,
            created_at=event.created_at,
        )


def get_message_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> MessageService:
    return MessageService(db)
