from __future__ import annotations

import importlib.metadata
import threading
from pathlib import Path

from document_and_text_data_resource_construction_system.models import ParseResult
from document_and_text_data_resource_construction_system.parsers.base import (
    DocumentParser,
    ParserUnavailableError,
    UnsupportedDocumentError,
)
from document_and_text_data_resource_construction_system.parsers.fast import annotate_structure, text_quality
from document_and_text_data_resource_construction_system.parsers.native import NativeTextParser


class MarkItDownParser(DocumentParser):
    """Fast semantic conversion for documents that already contain text."""

    SUPPORTED = {
        ".docx",
        ".pdf",
        ".html",
        ".htm",
        ".pptx",
        ".xlsx",
        ".xls",
        ".csv",
    }

    def __init__(self) -> None:
        self._converter = None
        self._lock = threading.Lock()
        self._block_parser = NativeTextParser()

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUPPORTED

    def parse(self, path: Path, visual_output_dir: Path | None = None) -> ParseResult:
        if not self.supports(path):
            raise UnsupportedDocumentError(
                f"MarkItDown 不支持 {path.suffix.lower() or '未知格式'}"
            )

        converter = self._get_converter()
        try:
            # Reuse one initialized converter throughout a folder batch.
            with self._lock:
                result = converter.convert(path)
        except Exception as exc:
            raise ParserUnavailableError(f"MarkItDown 转换失败：{exc}") from exc

        markdown = str(getattr(result, "text_content", "") or "").strip()
        if not markdown or not text_quality(markdown):
            raise ParserUnavailableError(
                "MarkItDown 未提取到足够的有效文本；PDF/图片可能需要 OCR。"
            )

        blocks = self._block_parser._text_to_blocks(markdown)
        annotate_structure(blocks)
        suffix = path.suffix.lower()
        warning = (
            "MarkItDown 输出以 Markdown 语义顺序定位，不提供原始页面坐标。"
            if suffix != ".pdf"
            else "文本型 PDF 已走 MarkItDown 快速通道；页码和页面坐标不作为本阶段输出。"
        )
        try:
            version = importlib.metadata.version("markitdown")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
        return ParseResult(
            parser_name="markitdown",
            parser_version=version,
            blocks=blocks,
            markdown=markdown,
            warnings=[warning],
            raw_summary={
                "route": "markitdown",
                "source_type": suffix,
                "block_count": len(blocks),
                "ocr_used": False,
            },
        )

    def _get_converter(self):
        with self._lock:
            if self._converter is not None:
                return self._converter
            try:
                from markitdown import MarkItDown
            except ImportError as exc:
                raise ParserUnavailableError(
                    "MarkItDown 未安装。请执行：python -m pip install -r requirements.txt"
                ) from exc
            self._converter = MarkItDown(enable_plugins=False)
            return self._converter
