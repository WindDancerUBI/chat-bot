from fastapi import APIRouter
from typing import List, Dict, Any
from app.router import session_router, user_router, config_router, upload_router

openapi_tags: List[Dict[str, Any]] = [
    {"name": "用户模块", "description": "用户登录与注册"},
    {"name": "会话模块", "description": "会话创建、消息任务、事件订阅与历史读取"},
    {"name": "配置模块", "description": "LLM 与 Agent 配置的增删改查"},
    {"name": "文件上传模块", "description": "用户附件上传与附件详情查询"},
]

api_router = APIRouter()

api_router.include_router(user_router.router, prefix="/api")
api_router.include_router(config_router.router, prefix="/api")
api_router.include_router(upload_router.router, prefix="/api")
api_router.include_router(session_router.router, prefix="/api")
