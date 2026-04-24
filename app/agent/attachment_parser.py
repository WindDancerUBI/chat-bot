from __future__ import annotations

import csv
import io
from typing import Any

from app.agent.state import AttachmentContext
from app.lib.storage.object.base import ObjectStorage

_TEXT_MIME_PREFIXES = ("text/",)
_TEXT_MIME_TYPES = {
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-javascript",
}
_TABULAR_SUFFIXES = ("csv", "tsv")


class AttachmentParser:
    def __init__(self, storage: ObjectStorage) -> None:
        self._storage = storage

    async def enrich_contexts(
        self,
        attachments: list[AttachmentContext],
        *,
        multimodal_enabled: bool,
    ) -> list[AttachmentContext]:
        enriched: list[AttachmentContext] = []
        for attachment in attachments:
            if attachment.get("content") is not None or attachment.get("summary") is not None:
                enriched.append(attachment)
                continue
            enriched.append(
                await self._parse_context(
                    attachment,
                    multimodal_enabled=multimodal_enabled,
                )
            )
        return enriched

    async def _parse_context(
        self,
        attachment: AttachmentContext,
        *,
        multimodal_enabled: bool,
    ) -> AttachmentContext:
        raw_bytes = await self._storage.download(attachment["storage_key"])
        mime_type = (attachment.get("mime_type") or "application/octet-stream").lower()

        if multimodal_enabled and mime_type.startswith("image/"):
            return {
                **attachment,
                "summary": f"图片附件 {attachment['file_name']} 可直接交给多模态模型处理",
            }

        if mime_type.startswith(_TEXT_MIME_PREFIXES) or mime_type in _TEXT_MIME_TYPES:
            text = self._decode_text(raw_bytes)
            summary = self._summarize_text(attachment["file_name"], text)
            return {**attachment, "content": text, "summary": summary}

        if any(suffix in mime_type for suffix in _TABULAR_SUFFIXES) or attachment["file_name"].lower().endswith((".csv", ".tsv")):
            text = self._decode_text(raw_bytes)
            summary = self._summarize_table(text, attachment["file_name"])
            return {**attachment, "content": text, "summary": summary}

        if mime_type.startswith("image/"):
            return {
                **attachment,
                "summary": (
                    f"图片附件 {attachment['file_name']} 当前未做 OCR，"
                    "非多模态模型只能使用文件元数据，请优先切换多模态模型或补充文字描述"
                ),
            }

        if mime_type.startswith("audio/") or mime_type.startswith("video/"):
            return {
                **attachment,
                "summary": (
                    f"音视频附件 {attachment['file_name']} 当前未接入转写链路，"
                    "请改用多模态模型或提供文字说明"
                ),
            }

        if attachment["file_name"].lower().endswith((".pdf", ".docx", ".xlsx")):
            return {
                **attachment,
                "summary": (
                    f"文档附件 {attachment['file_name']} 已下载，但当前仅提供文件元数据。"
                    "如需精确正文提取，可在执行阶段下载到沙箱后进一步处理"
                ),
            }

        return {
            **attachment,
            "summary": f"附件 {attachment['file_name']} 暂无直接解析器，已保留对象存储引用",
        }

    @staticmethod
    def _decode_text(raw_bytes: bytes) -> str:
        for encoding in ("utf-8", "utf-8-sig", "gbk", "latin-1"):
            try:
                return raw_bytes.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw_bytes.decode("utf-8", errors="replace")

    @staticmethod
    def _summarize_text(file_name: str, text: str, limit: int = 800) -> str:
        compact = " ".join(text.split())
        preview = compact[:limit]
        suffix = "..." if len(compact) > limit else ""
        return f"{file_name} 文本摘要：{preview}{suffix}"

    @staticmethod
    def _summarize_table(text: str, file_name: str, sample_rows: int = 5) -> str:
        stream = io.StringIO(text)
        dialect = csv.excel_tab if file_name.lower().endswith(".tsv") else csv.excel
        reader = csv.reader(stream, dialect=dialect)
        rows = list(reader)
        if not rows:
            return f"{file_name} 表格为空"
        headers = rows[0]
        examples = rows[1 : 1 + sample_rows]
        return (
            f"{file_name} 表格摘要：表头={headers}，"
            f"样例行={examples}，总行数约={len(rows)}"
        )