from __future__ import annotations

import importlib
import uuid
from types import SimpleNamespace

import pytest

from app.lib.handler.exception import NotFoundError

builder_module = importlib.import_module("app.agent.builder")


class _FakeChatOpenAI:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    def with_structured_output(self, schema):
        return {"schema": schema, "kwargs": self.kwargs}


class _FakeDb:
    def __init__(self, row) -> None:
        self.row = row

    async def scalar(self, _stmt):
        return self.row


def test_llm_builder_build_sets_expected_chatopenai_args(monkeypatch) -> None:
    monkeypatch.setattr(builder_module, "ChatOpenAI", _FakeChatOpenAI)

    llm = builder_module.LLMBuilder.build(
        {
            "base_url": "https://example.com/v1",
            "api_key": "secret-key",
            "model_name": "gpt-4o-mini",
            "temperature": 0.3,
            "max_tokens": 4096,
        },
        streaming=True,
    )

    assert llm.kwargs["base_url"] == "https://example.com/v1"
    assert llm.kwargs["api_key"] == "secret-key"
    assert llm.kwargs["model"] == "gpt-4o-mini"
    assert llm.kwargs["temperature"] == 0.3
    assert llm.kwargs["streaming"] is True
    assert llm.kwargs["model_kwargs"] == {"max_tokens": 4096}


def test_llm_builder_build_structured_wraps_schema(monkeypatch) -> None:
    monkeypatch.setattr(builder_module, "ChatOpenAI", _FakeChatOpenAI)

    structured = builder_module.LLMBuilder.build_structured(
        {"base_url": "https://example.com/v1", "api_key": "secret-key", "model_name": "gpt-4o-mini"},
        schema=dict,
    )

    assert structured["schema"] is dict
    assert structured["kwargs"]["model"] == "gpt-4o-mini"


def test_detect_capabilities_prefers_explicit_multimodal_flag() -> None:
    capabilities = builder_module.LLMBuilder.detect_capabilities(
        {"model_name": "deepseek-chat", "multimodal": True}
    )
    assert capabilities.multimodal is True


def test_detect_capabilities_uses_model_name_heuristic() -> None:
    capabilities = builder_module.LLMBuilder.detect_capabilities(
        {"model_name": "gpt-4o-mini"}
    )
    assert capabilities.multimodal is True


@pytest.mark.asyncio
async def test_load_llm_config_returns_config_from_db() -> None:
    user_id = uuid.uuid4()
    row = SimpleNamespace(llm_config={"model_name": "gpt-4o-mini"})

    config = await builder_module.LLMBuilder.load_llm_config(user_id, _FakeDb(row))

    assert config == {"model_name": "gpt-4o-mini"}


@pytest.mark.asyncio
async def test_load_llm_config_raises_when_missing() -> None:
    with pytest.raises(NotFoundError):
        await builder_module.LLMBuilder.load_llm_config(uuid.uuid4(), _FakeDb(None))


@pytest.mark.asyncio
async def test_get_llm_bundle_from_db_returns_model_config_and_capabilities(monkeypatch) -> None:
    monkeypatch.setattr(builder_module, "ChatOpenAI", _FakeChatOpenAI)
    row = SimpleNamespace(
        llm_config={
            "base_url": "https://example.com/v1",
            "api_key": "secret-key",
            "model_name": "gpt-4o-mini",
        }
    )

    llm, config, capabilities = await builder_module.LLMBuilder.get_llm_bundle_from_db(
        uuid.uuid4(),
        _FakeDb(row),
        streaming=False,
    )

    assert llm.kwargs["model"] == "gpt-4o-mini"
    assert config["model_name"] == "gpt-4o-mini"
    assert capabilities.multimodal is True