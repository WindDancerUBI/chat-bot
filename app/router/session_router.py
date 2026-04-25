from __future__ import annotations

import asyncio
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.lib.handler.response import Response
from app.schema.session_schema import (
    CancelMessageResponseSchema,
    MessageEventsResponseSchema,
    RetryMessageAcceptedSchema,
    SendMessageAcceptedSchema,
    SendMessageSchema,
)
from app.schema.user_schema import UserProfileSchema
from app.service.session_service import SessionService, get_session_service
from app.service.jwt_auth_service import get_auth_user

router = APIRouter(tags=["会话模块"], prefix="/sessions")


@router.post(
    "/{session_id}/messages",
    status_code=202,
    summary="发送消息并创建后台任务",
    response_model=Response[SendMessageAcceptedSchema],
)
async def send_message(
    session_id: str,
    body: SendMessageSchema,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> Response[SendMessageAcceptedSchema]:
    data = await session_service.create_message_job(
        session_id=session_id,
        user_id=current_user.id,
        message=body.message,
        attachment_ids=body.attachment_ids,
    )
    return Response.ok(data=data, msg="消息已入队")


@router.post(
    "/{session_id}/messages/{message_id}/cancel",
    summary="取消正在执行的 assistant 消息",
    response_model=Response[CancelMessageResponseSchema],
)
async def cancel_message(
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> Response[CancelMessageResponseSchema]:
    data = await session_service.cancel_message(
        session_id=session_id,
        message_id=message_id,
        user_id=current_user.id,
    )
    return Response.ok(data=data, msg="消息已取消")


@router.post(
    "/{session_id}/messages/{message_id}/retry",
    status_code=202,
    summary="重试失败或取消的 assistant 消息",
    response_model=Response[RetryMessageAcceptedSchema],
)
async def retry_message(
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> Response[RetryMessageAcceptedSchema]:
    data = await session_service.retry_message(
        session_id=session_id,
        message_id=message_id,
        user_id=current_user.id,
    )
    return Response.ok(data=data, msg="消息已重新入队")


@router.get(
    "/{session_id}/messages/{message_id}/events",
    summary="获取 assistant 消息事件历史",
    response_model=Response[MessageEventsResponseSchema],
)
async def list_message_events(
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
) -> Response[MessageEventsResponseSchema]:
    data = await session_service.list_events(
        session_id=session_id,
        message_id=message_id,
        user_id=current_user.id,
    )
    return Response.ok(data=data, msg="获取事件成功")


@router.get(
    "/{session_id}/messages/{message_id}/events/stream",
    summary="订阅 assistant 消息事件 SSE",
)
async def stream_message_events(
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: Annotated[UserProfileSchema, Depends(get_auth_user)],
    session_service: Annotated[SessionService, Depends(get_session_service)],
    after_sequence: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    async def event_generator():
        last_sequence = after_sequence
        while True:
            events = await session_service.list_events_since(
                session_id=session_id,
                message_id=message_id,
                user_id=current_user.id,
                after_sequence=last_sequence,
            )
            for event in events:
                last_sequence = event["sequence"]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

            if not events and await session_service.is_message_terminal(
                session_id=session_id,
                message_id=message_id,
                user_id=current_user.id,
            ):
                break

            await asyncio.sleep(1)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
