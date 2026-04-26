from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, TypeVar

from langchain_core.messages import BaseMessage, SystemMessage
from pydantic import BaseModel

from app.agent.builder import LLMBuilder

StructuredOutputT = TypeVar("StructuredOutputT", bound=BaseModel)


JSON_OUTPUT_INSTRUCTION = """结构化输出要求：
- 只能返回一个合法 JSON 对象。
- 不要输出 Markdown 代码块。
- 不要输出任何额外解释、前后缀或自然语言。
- JSON 对象必须符合下面的 JSON Schema：
{schema}
"""


async def invoke_prompt_structured(
    llm_config: dict[str, Any],
    schema: type[StructuredOutputT],
    messages: Sequence[BaseMessage],
    *,
    builder: type[LLMBuilder] = LLMBuilder,
) -> StructuredOutputT:
    """Ask the model for JSON in the prompt and validate it locally."""
    llm = builder.build(llm_config)
    response = await llm.ainvoke(_prepend_json_instruction(schema, messages))
    return _parse_structured_response(schema, response)


def _prepend_json_instruction(
    schema: type[StructuredOutputT],
    messages: Sequence[BaseMessage],
) -> list[BaseMessage]:
    return [
        SystemMessage(
            content=JSON_OUTPUT_INSTRUCTION.format(
                schema=json.dumps(schema.model_json_schema(), ensure_ascii=False)
            )
        ),
        *messages,
    ]


def _parse_structured_response(
    schema: type[StructuredOutputT],
    response: Any,
) -> StructuredOutputT:
    content = _extract_text_content(response)
    payload = json.loads(_extract_json_object(_strip_code_fence(content)))
    return schema.model_validate(payload)


def _extract_text_content(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_extract_content_part(part) for part in content).strip()
    return str(content)


def _extract_content_part(part: Any) -> str:
    if isinstance(part, str):
        return part
    if isinstance(part, dict):
        text = part.get("text") or part.get("content")
        return str(text) if text is not None else ""
    text = getattr(part, "text", None) or getattr(part, "content", None)
    return str(text) if text is not None else ""


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped

    lines = stripped.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _extract_json_object(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped

    start = stripped.find("{")
    if start < 0:
        raise ValueError("LLM response does not contain a JSON object")

    depth = 0
    in_string = False
    escaping = False
    for index in range(start, len(stripped)):
        char = stripped[index]
        if in_string:
            if escaping:
                escaping = False
            elif char == "\\":
                escaping = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return stripped[start : index + 1]

    raise ValueError("LLM response contains incomplete JSON object")
