from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from langchain_openai import ChatOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.handler.exception import NotFoundError
from app.model import ConfigModel


@dataclass(slots=True, frozen=True)
class ModelCapabilities:
    multimodal: bool


class LLMBuilder:
    @staticmethod
    def build(llm_config: dict[str, Any], *, streaming: bool = False) -> ChatOpenAI:
        return ChatOpenAI(
            base_url=llm_config["base_url"],
            api_key=llm_config["api_key"],
            model=llm_config["model_name"],
            temperature=llm_config.get("temperature", 0.7),
            model_kwargs={"max_tokens": llm_config.get("max_tokens", 2048)},
            streaming=streaming,
        )

    @classmethod
    def build_structured(
        cls,
        llm_config: dict[str, Any],
        schema: type[Any],
    ) -> Any:
        return cls.build(llm_config).with_structured_output(schema)

    @staticmethod
    def detect_capabilities(llm_config: dict[str, Any]) -> ModelCapabilities:
        explicit = llm_config.get("multimodal")
        if explicit is not None:
            return ModelCapabilities(multimodal=bool(explicit))

        model_name = str(llm_config.get("model_name", "")).lower()
        multimodal_markers = (
            "gpt-4o",
            "gpt-4.1",
            "omni",
            "vision",
            "claude-3",
            "claude-sonnet-4",
            "gemini",
            "qwen-vl",
            "vl-",
        )
        return ModelCapabilities(
            multimodal=any(marker in model_name for marker in multimodal_markers)
        )

    @staticmethod
    async def load_llm_config(
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> dict[str, Any]:
        row = await db.scalar(
            select(ConfigModel).where(ConfigModel.user_id == user_id)
        )
        if row is None or row.llm_config is None:
            raise NotFoundError("尚未配置 LLM，请先完成模型配置")
        return row.llm_config

    @classmethod
    async def get_llm_from_db(
        cls,
        user_id: uuid.UUID,
        db: AsyncSession,
        *,
        streaming: bool = False,
    ) -> ChatOpenAI:
        llm_config = await cls.load_llm_config(user_id, db)
        return cls.build(llm_config, streaming=streaming)

    @classmethod
    async def get_llm_bundle_from_db(
        cls,
        user_id: uuid.UUID,
        db: AsyncSession,
        *,
        streaming: bool = False,
    ) -> tuple[ChatOpenAI, dict[str, Any], ModelCapabilities]:
        llm_config = await cls.load_llm_config(user_id, db)
        return (
            cls.build(llm_config, streaming=streaming),
            llm_config,
            cls.detect_capabilities(llm_config),
        )