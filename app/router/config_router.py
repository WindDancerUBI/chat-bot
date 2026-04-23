import logging
from fastapi import APIRouter, Depends

from app.lib.handler.response import Response
from app.schema.config_schema import (
    AgentConfigSchema,
    AgentConfigUpsertSchema,
    LLMConfigSchema,
    LLMConfigUpsertSchema,
)
from app.schema.user_schema import UserProfileSchema
from app.service.config_service import ConfigService, get_config_service
from app.service.jwt_auth_service import get_auth_user

logger = logging.getLogger(__name__)

router = APIRouter(tags=["配置模块"], prefix="/config")


# ── LLM 配置 ───────────────────────────────────────────────────────────────────


@router.get(
    "/llm",
    summary="获取 LLM 配置",
    description="获取当前用户的 LLM 配置，api_key 已脱敏。",
    response_model=Response[LLMConfigSchema],
)
async def get_llm_config(
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    data = await config_service.get_llm_config(current_user.id)
    return Response.ok(data=data, msg="获取 LLM 配置成功")


@router.put(
    "/llm",
    summary="创建或更新 LLM 配置",
    description="传入完整参数进行 upsert，已存在则覆盖，不存在则创建。",
    response_model=Response[LLMConfigSchema],
)
async def upsert_llm_config(
    body: LLMConfigUpsertSchema,
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    data = await config_service.upsert_llm_config(current_user.id, body)
    return Response.ok(data=data, msg="LLM 配置保存成功")


@router.delete(
    "/llm",
    summary="删除 LLM 配置",
    description="清空当前用户的 LLM 配置字段。",
    response_model=Response[None],
)
async def delete_llm_config(
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    await config_service.delete_llm_config(current_user.id)
    return Response.ok(msg="LLM 配置已删除")


# ── Agent 配置 ──────────────────────────────────────────────────────────────────


@router.get(
    "/agent",
    summary="获取 Agent 配置",
    response_model=Response[AgentConfigSchema],
)
async def get_agent_config(
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    data = await config_service.get_agent_config(current_user.id)
    return Response.ok(data=data, msg="获取 Agent 配置成功")


@router.put(
    "/agent",
    summary="创建或更新 Agent 配置",
    response_model=Response[AgentConfigSchema],
)
async def upsert_agent_config(
    body: AgentConfigUpsertSchema,
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    data = await config_service.upsert_agent_config(current_user.id, body)
    return Response.ok(data=data, msg="Agent 配置保存成功")


@router.delete(
    "/agent",
    summary="删除 Agent 配置",
    response_model=Response[None],
)
async def delete_agent_config(
    current_user: UserProfileSchema = Depends(get_auth_user),
    config_service: ConfigService = Depends(get_config_service),
):
    await config_service.delete_agent_config(current_user.id)
    return Response.ok(msg="Agent 配置已删除")
