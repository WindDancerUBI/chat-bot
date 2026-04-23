import uuid
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.handler.exception import BadRequestError, NotFoundError
from app.lib.storage.postgres import get_db_session
from app.model import ConfigModel
from app.schema.config_schema import (
    AgentConfigSchema,
    AgentConfigUpsertSchema,
    LLMConfigSchema,
    LLMConfigUpsertSchema,
)


def _mask_api_key(api_key: str) -> str:
    """将 api_key 脱敏处理，只显示首尾各 4 位。"""
    if len(api_key) <= 8:
        return "****"
    return f"{api_key[:4]}****{api_key[-4:]}"


async def _get_or_none(
    db_session: AsyncSession, user_id: uuid.UUID
) -> ConfigModel | None:
    return await db_session.scalar(
        select(ConfigModel).where(ConfigModel.user_id == user_id)
    )


class ConfigService:
    def __init__(self, db_session: AsyncSession):
        self._db_session = db_session

    # ── LLM 配置 ───────────────────────────────────────────────────────────────

    async def get_llm_config(self, user_id: uuid.UUID) -> LLMConfigSchema:
        row = await _get_or_none(self._db_session, user_id)
        if row is None or row.llm_config is None:
            raise NotFoundError("尚未配置 LLM，请先通过 PUT /api/config/llm 创建配置")
        cfg = row.llm_config
        return LLMConfigSchema(
            base_url=cfg["base_url"],
            api_key_masked=_mask_api_key(cfg["api_key"]),
            model_name=cfg["model_name"],
            temperature=cfg["temperature"],
            max_tokens=cfg["max_tokens"],
        )

    async def upsert_llm_config(
        self, user_id: uuid.UUID, payload: LLMConfigUpsertSchema
    ) -> LLMConfigSchema:
        row = await _get_or_none(self._db_session, user_id)
        llm_data = payload.model_dump()
        if row is None:
            row = ConfigModel(user_id=user_id, llm_config=llm_data)
            self._db_session.add(row)
        else:
            row.llm_config = llm_data
        await self._db_session.commit()
        await self._db_session.refresh(row)
        return LLMConfigSchema(
            base_url=llm_data["base_url"],
            api_key_masked=_mask_api_key(llm_data["api_key"]),
            model_name=llm_data["model_name"],
            temperature=llm_data["temperature"],
            max_tokens=llm_data["max_tokens"],
        )

    async def delete_llm_config(self, user_id: uuid.UUID) -> None:
        row = await _get_or_none(self._db_session, user_id)
        if row is None or row.llm_config is None:
            raise NotFoundError("LLM 配置不存在")
        row.llm_config = None
        await self._db_session.commit()

    # ── Agent 配置 ─────────────────────────────────────────────────────────────

    async def get_agent_config(self, user_id: uuid.UUID) -> AgentConfigSchema:
        row = await _get_or_none(self._db_session, user_id)
        if row is None or row.agent_config is None:
            raise NotFoundError(
                "尚未配置 Agent，请先通过 PUT /api/config/agent 创建配置"
            )
        cfg = row.agent_config
        return AgentConfigSchema(
            max_iterations=cfg["max_iterations"],
            max_retries=cfg["max_retries"],
            max_search_results=cfg["max_search_results"],
        )

    async def upsert_agent_config(
        self, user_id: uuid.UUID, payload: AgentConfigUpsertSchema
    ) -> AgentConfigSchema:
        row = await _get_or_none(self._db_session, user_id)
        agent_data = payload.model_dump()
        if row is None:
            row = ConfigModel(user_id=user_id, agent_config=agent_data)
            self._db_session.add(row)
        else:
            row.agent_config = agent_data
        await self._db_session.commit()
        await self._db_session.refresh(row)
        return AgentConfigSchema(**agent_data)

    async def delete_agent_config(self, user_id: uuid.UUID) -> None:
        row = await _get_or_none(self._db_session, user_id)
        if row is None or row.agent_config is None:
            raise NotFoundError("Agent 配置不存在")
        row.agent_config = None
        await self._db_session.commit()


def get_config_service(
    db_session: AsyncSession = Depends(get_db_session),
) -> ConfigService:
    return ConfigService(db_session)
