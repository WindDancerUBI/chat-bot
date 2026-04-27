from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import json
import uuid
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.storage.redis import get_redis
from app.model import MessageEventModel
from app.schema.session_schema import MessageEventSchema


@dataclass(slots=True)
class StoredMessageEvent:
    id: uuid.UUID
    message_id: uuid.UUID
    step_id: uuid.UUID | None
    sequence: int
    event_type: str
    source: str
    message_status: str
    display_text: str | None
    event_data: dict[str, Any]
    created_at: datetime
    stream_id: str | None = None


@dataclass(slots=True)
class MessageEventBatch:
    events: list[StoredMessageEvent]
    last_stream_id: str | None = None


class MessageEventStore:
    def __init__(
        self,
        db: AsyncSession,
        *,
        redis_client: Redis | None = None,
        stream_ttl_seconds: int = 60 * 60 * 24,
    ) -> None:
        self._db = db
        self._redis = redis_client
        self._stream_ttl_seconds = stream_ttl_seconds

    @property
    def supports_live_stream(self) -> bool:
        return self._redis is not None

    async def append(
        self,
        *,
        message_id: uuid.UUID,
        step_id: uuid.UUID | None,
        event_type: str,
        source: str,
        message_status: str,
        display_text: str | None,
        event_data: dict[str, Any],
    ) -> StoredMessageEvent:
        if self._redis is None:
            event = await self._append_to_database(
                message_id=message_id,
                step_id=step_id,
                event_type=event_type,
                source=source,
                message_status=message_status,
                display_text=display_text,
                event_data=event_data,
            )
            self._db.add(self._to_model(event))
            return event

        sequence = await self._next_sequence_from_stream(message_id)
        event = StoredMessageEvent(
            id=uuid.uuid7(),
            message_id=message_id,
            step_id=step_id,
            sequence=sequence,
            event_type=event_type,
            source=source,
            message_status=message_status,
            display_text=display_text,
            event_data=dict(event_data),
            created_at=datetime.now(UTC),
        )
        stream_id = await self._redis.xadd(
            self._stream_key(message_id),
            {"payload": json.dumps(self._encode_event(event), ensure_ascii=False)},
        )
        event.stream_id = stream_id
        await self._redis.expire(self._stream_key(message_id), self._stream_ttl_seconds)
        await self._redis.expire(
            self._sequence_key(message_id), self._stream_ttl_seconds
        )
        return event

    async def list_events(
        self,
        *,
        message_id: uuid.UUID,
        after_sequence: int = 0,
    ) -> MessageEventBatch:
        rows = (
            (
                await self._db.execute(
                    select(MessageEventModel)
                    .where(
                        MessageEventModel.message_id == message_id,
                        MessageEventModel.sequence > after_sequence,
                    )
                    .order_by(MessageEventModel.sequence)
                )
            )
            .scalars()
            .all()
        )
        database_events = [self.from_model(row) for row in rows]

        if self._redis is None:
            return MessageEventBatch(events=database_events)

        persisted_sequence = (
            database_events[-1].sequence if database_events else after_sequence
        )
        stream_batch = await self.read_stream_events(
            message_id=message_id,
            after_sequence=persisted_sequence,
        )
        return MessageEventBatch(
            events=[*database_events, *stream_batch.events],
            last_stream_id=stream_batch.last_stream_id,
        )

    async def read_stream_events(
        self,
        *,
        message_id: uuid.UUID,
        after_sequence: int = 0,
    ) -> MessageEventBatch:
        if self._redis is None:
            return MessageEventBatch(events=[])

        entries = await self._redis.xrange(
            self._stream_key(message_id), min="-", max="+"
        )
        events: list[StoredMessageEvent] = []
        last_stream_id: str | None = None
        for stream_id, data in entries:
            event = self._decode_event(stream_id, data)
            if event.sequence <= after_sequence:
                continue
            events.append(event)
            last_stream_id = stream_id
        return MessageEventBatch(events=events, last_stream_id=last_stream_id)

    async def wait_for_stream_events(
        self,
        *,
        message_id: uuid.UUID,
        last_stream_id: str | None,
        block_ms: int = 15_000,
    ) -> MessageEventBatch:
        if self._redis is None:
            return MessageEventBatch(events=[])

        streams = await self._redis.xread(
            {self._stream_key(message_id): last_stream_id or "$"},
            block=block_ms,
        )
        if not streams:
            return MessageEventBatch(events=[], last_stream_id=last_stream_id)

        _, entries = streams[0]
        events: list[StoredMessageEvent] = []
        current_stream_id = last_stream_id
        for stream_id, data in entries:
            events.append(self._decode_event(stream_id, data))
            current_stream_id = stream_id
        return MessageEventBatch(events=events, last_stream_id=current_stream_id)

    async def persist_stream_to_database(self, *, message_id: uuid.UUID) -> None:
        if self._redis is None:
            return

        current_sequence = await self._db.scalar(
            select(func.max(MessageEventModel.sequence)).where(
                MessageEventModel.message_id == message_id
            )
        )
        batch = await self.read_stream_events(
            message_id=message_id,
            after_sequence=int(current_sequence or 0),
        )
        for event in batch.events:
            self._db.add(self._to_model(event))

    async def clear(self, *, message_id: uuid.UUID) -> None:
        if self._redis is None:
            return
        await self._redis.delete(
            self._stream_key(message_id),
            self._sequence_key(message_id),
        )

    async def _append_to_database(
        self,
        *,
        message_id: uuid.UUID,
        step_id: uuid.UUID | None,
        event_type: str,
        source: str,
        message_status: str,
        display_text: str | None,
        event_data: dict[str, Any],
    ) -> StoredMessageEvent:
        current_sequence = await self._db.scalar(
            select(func.max(MessageEventModel.sequence)).where(
                MessageEventModel.message_id == message_id
            )
        )
        return StoredMessageEvent(
            id=uuid.uuid7(),
            message_id=message_id,
            step_id=step_id,
            sequence=int(current_sequence or 0) + 1,
            event_type=event_type,
            source=source,
            message_status=message_status,
            display_text=display_text,
            event_data=dict(event_data),
            created_at=datetime.now(UTC),
        )

    async def _next_sequence_from_stream(self, message_id: uuid.UUID) -> int:
        if self._redis is None:
            raise RuntimeError("redis client is not available")
        return int(await self._redis.incr(self._sequence_key(message_id)))

    @staticmethod
    def from_model(event: MessageEventModel) -> StoredMessageEvent:
        return StoredMessageEvent(
            id=event.id,
            message_id=event.message_id,
            step_id=event.step_id,
            sequence=event.sequence,
            event_type=event.event_type,
            source=event.source,
            message_status=event.message_status,
            display_text=event.display_text,
            event_data=dict(event.event_data),
            created_at=event.created_at,
        )

    @staticmethod
    def to_schema(event: StoredMessageEvent) -> MessageEventSchema:
        event_data = dict(event.event_data)
        event_data.setdefault("type", event.event_type)
        event_data.setdefault("sequence", event.sequence)
        event_data.setdefault("status", event.message_status)
        event_data.setdefault("timestamp", event.created_at.isoformat())

        return MessageEventSchema(
            id=event.id,
            message_id=event.message_id,
            step_id=event.step_id,
            sequence=event.sequence,
            type=str(event_data.get("type") or event.event_type),
            event_type=event.event_type,
            source=event.source,
            status=event.message_status,
            message_status=event.message_status,
            display_text=event.display_text,
            event_data=event_data,
            created_at=event.created_at,
        )

    @staticmethod
    def _to_model(event: StoredMessageEvent) -> MessageEventModel:
        return MessageEventModel(
            id=event.id,
            message_id=event.message_id,
            step_id=event.step_id,
            event_type=event.event_type,
            source=event.source,
            message_status=event.message_status,
            display_text=event.display_text,
            event_data=dict(event.event_data),
            sequence=event.sequence,
            created_at=event.created_at,
        )

    @staticmethod
    def _encode_event(event: StoredMessageEvent) -> dict[str, Any]:
        return {
            "id": str(event.id),
            "message_id": str(event.message_id),
            "step_id": str(event.step_id) if event.step_id is not None else None,
            "sequence": event.sequence,
            "event_type": event.event_type,
            "source": event.source,
            "message_status": event.message_status,
            "display_text": event.display_text,
            "event_data": event.event_data,
            "created_at": event.created_at.isoformat(),
        }

    @staticmethod
    def _decode_event(stream_id: str, data: dict[str, Any]) -> StoredMessageEvent:
        payload = json.loads(str(data["payload"]))
        return StoredMessageEvent(
            id=uuid.UUID(str(payload["id"])),
            message_id=uuid.UUID(str(payload["message_id"])),
            step_id=(
                uuid.UUID(str(payload["step_id"])) if payload.get("step_id") else None
            ),
            sequence=int(payload["sequence"]),
            event_type=str(payload["event_type"]),
            source=str(payload["source"]),
            message_status=str(payload["message_status"]),
            display_text=payload.get("display_text"),
            event_data=dict(payload.get("event_data") or {}),
            created_at=datetime.fromisoformat(str(payload["created_at"])),
            stream_id=stream_id,
        )

    @staticmethod
    def _stream_key(message_id: uuid.UUID) -> str:
        return f"message-events:{message_id}:stream"

    @staticmethod
    def _sequence_key(message_id: uuid.UUID) -> str:
        return f"message-events:{message_id}:sequence"


def build_message_event_store(db: AsyncSession) -> MessageEventStore:
    redis_client = get_redis().client if get_redis().is_initialized else None
    return MessageEventStore(db, redis_client=redis_client)
