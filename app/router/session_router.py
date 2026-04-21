from typing import Annotated
import uuid
from fastapi import APIRouter, Depends

router = APIRouter(tags=["会话模块"], prefix="/sessions")


@router.patch("/chat", summary="更新会话")
async def chat():
    pass
