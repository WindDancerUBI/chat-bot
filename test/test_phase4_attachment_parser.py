from __future__ import annotations

import pytest

from app.agent.attachment_parser import AttachmentParser
from test.phase4_helpers import FakeStorage, make_attachment


@pytest.mark.asyncio
async def test_attachment_parser_enriches_plain_text_content() -> None:
    attachment = make_attachment(
        file_name="notes.txt",
        mime_type="text/plain",
        storage_key="uploads/demo/notes.txt",
    )
    parser = AttachmentParser(FakeStorage({"uploads/demo/notes.txt": "第一行\n第二行".encode("utf-8")}))

    enriched = await parser.enrich_contexts([attachment], multimodal_enabled=False)

    assert enriched[0]["content"] == "第一行\n第二行"
    assert "notes.txt 文本摘要" in enriched[0]["summary"]


@pytest.mark.asyncio
async def test_attachment_parser_summarizes_csv_table() -> None:
    attachment = make_attachment(
        file_name="sales.csv",
        mime_type="application/octet-stream",
        storage_key="uploads/demo/sales.csv",
    )
    parser = AttachmentParser(
        FakeStorage({"uploads/demo/sales.csv": "name,amount\nA,10\nB,20\n".encode("utf-8")})
    )

    enriched = await parser.enrich_contexts([attachment], multimodal_enabled=False)

    assert "sales.csv 表格摘要" in enriched[0]["summary"]
    assert "表头=['name', 'amount']" in enriched[0]["summary"]


@pytest.mark.asyncio
async def test_attachment_parser_marks_image_limit_for_non_multimodal_model() -> None:
    attachment = make_attachment(
        file_name="design.png",
        mime_type="image/png",
        storage_key="uploads/demo/design.png",
    )
    parser = AttachmentParser(FakeStorage({"uploads/demo/design.png": b"png-binary"}))

    enriched = await parser.enrich_contexts([attachment], multimodal_enabled=False)

    assert "当前未做 OCR" in enriched[0]["summary"]


@pytest.mark.asyncio
async def test_attachment_parser_keeps_image_for_multimodal_model() -> None:
    attachment = make_attachment(
        file_name="poster.png",
        mime_type="image/png",
        storage_key="uploads/demo/poster.png",
    )
    parser = AttachmentParser(FakeStorage({"uploads/demo/poster.png": b"png-binary"}))

    enriched = await parser.enrich_contexts([attachment], multimodal_enabled=True)

    assert "可直接交给多模态模型处理" in enriched[0]["summary"]