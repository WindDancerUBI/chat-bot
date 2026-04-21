from fastapi import APIRouter
from typing import List, Dict, Any

from app.router import session_router, user_router

openapi_tags: List[Dict[str, Any]] = [
    {"name": "用户模块", "description": "用户登录与注册"},
    {"name": "会话模块", "description": "会话创建、列表与更新"},
]


def create_api_router():
    api_router = APIRouter()

    api_router.include_router(user_router.router, prefix="/api")
    # api_router.include_router(session_router.router, prefix="/api")

    return api_router


router = create_api_router()
