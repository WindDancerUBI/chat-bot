from typing import Optional
from pydantic import BaseModel, Field

# ── LLM 配置 ──────────────────────────────────────────────────────────────────


class LLMConfigUpsertSchema(BaseModel):
    base_url: str = Field(
        ..., description="API Base URL，例如 https://api.openai.com/v1"
    )
    api_key: str = Field(..., description="API Key")
    model_name: str = Field(..., description="模型名称，例如 gpt-4o-mini")
    temperature: float = Field(0.7, ge=0.0, le=2.0, description="温度参数，0~2")
    max_tokens: int = Field(2048, ge=1, le=32768, description="最大 Token 数")


class LLMConfigSchema(BaseModel):
    base_url: str
    api_key_masked: str = Field(..., description="脱敏后的 API Key")
    model_name: str
    temperature: float
    max_tokens: int


# ── Agent 配置 ─────────────────────────────────────────────────────────────────


class AgentConfigUpsertSchema(BaseModel):
    max_iterations: int = Field(10, ge=1, le=100, description="最大迭代次数")
    max_retries: int = Field(3, ge=0, le=10, description="最大重试次数")
    max_search_results: int = Field(5, ge=1, le=50, description="最大搜索结果数")


class AgentConfigSchema(BaseModel):
    max_iterations: int
    max_retries: int
    max_search_results: int


# ── 会话消息 ───────────────────────────────────────────────────────────────────


class SessionRequestSchema(BaseModel):
    message: str = Field(..., min_length=1, max_length=4096, description="用户输入消息")


class SessionResponseSchema(BaseModel):
    reply: str = Field(..., description="大模型回复内容")
