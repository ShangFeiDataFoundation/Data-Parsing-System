from __future__ import annotations

from pathlib import Path

from document_and_text_data_resource_construction_system.models import ParseResult
from document_and_text_data_resource_construction_system.parsers.base import ParserUnavailableError, UnsupportedDocumentError
from document_and_text_data_resource_construction_system.parsers.native import NativeTextParser
from document_and_text_data_resource_construction_system.parsers.paddle import PPStructureV3Parser
from document_and_text_data_resource_construction_system.parsers.fast import FastDocumentParser, text_quality
from document_and_text_data_resource_construction_system.parsers.markitdown import MarkItDownParser


class AutoParser:
    def __init__(self) -> None:
        self.paddle = PPStructureV3Parser()
        self.native = NativeTextParser()
        self.fast = FastDocumentParser()
        self.markitdown = MarkItDownParser()

    def supports(self, path: Path) -> bool:
        return any(
            parser.supports(path)
            for parser in (self.markitdown, self.native, self.paddle)
        )

    def effective_engine(self, path: Path, engine: str = "auto") -> str:
        engine = engine.lower().strip()
        if engine == "fast":
            # Fast mode delegates non-PDF/image inputs to the native parser;
            # use that effective name so both choices share the same cache.
            return "fast" if self.paddle.supports(path) else "native"
        if engine in {"native", "pp-structurev3", "markitdown"}:
            return engine
        if engine != "auto":
            raise ValueError(f"未知解析引擎：{engine}")
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return "markitdown" if self._pdf_has_usable_text(path) else "pp-structurev3"
        if self.markitdown.supports(path):
            return "markitdown"
        if self.paddle.supports(path):
            return "pp-structurev3"
        if self.native.supports(path):
            return "native"
        raise UnsupportedDocumentError(f"不支持的文件类型：{path.suffix or '未知'}")

    def parse(
        self,
        path: Path,
        engine: str = "auto",
        visual_output_dir: Path | None = None,
        progress=None,
    ) -> ParseResult:
        engine = engine.lower().strip()
        if engine == "auto":
            engine = self.effective_engine(path, engine)
        if engine == "pp-structurev3":
            if not self.paddle.supports(path):
                raise UnsupportedDocumentError("PP-StructureV3 入口仅接受 PDF 和常见图片。")
            return self.paddle.parse(path, visual_output_dir)
        if engine == "markitdown":
            if not self.markitdown.supports(path):
                raise UnsupportedDocumentError(
                    "MarkItDown 入口仅接受 PDF、HTML 及常见 Office 文档。"
                )
            return self.markitdown.parse(path, visual_output_dir)
        if engine == "native":
            if not self.native.supports(path):
                raise UnsupportedDocumentError("轻量解析仅支持有文本层的电子文档。")
            return self.native.parse(path, visual_output_dir)
        if engine != "fast":
            raise ValueError(f"未知解析引擎：{engine}")

        if self.paddle.supports(path):
            return self.fast.parse(path, visual_output_dir, progress)
        if self.native.supports(path):
            return self.native.parse(path, visual_output_dir)
        raise UnsupportedDocumentError(f"不支持的文件类型：{path.suffix or '未知'}")

    def _pdf_has_usable_text(self, path: Path) -> bool:
        """Sample pages without OCR so electronic PDFs stay on the fast path."""
        try:
            import pymupdf
        except ImportError as exc:
            raise ParserUnavailableError("PDF 自动分流需要安装 PyMuPDF。") from exc

        try:
            with pymupdf.open(path) as document:
                count = len(document)
                if count == 0:
                    return False
                indexes = sorted({0, count - 1, count // 3, (count * 2) // 3})
                content_pages = 0
                usable_pages = 0
                for index in indexes:
                    page = document[index]
                    text = page.get_text("text") or ""
                    has_visual_content = bool(page.get_images() or page.get_drawings())
                    if text.strip() or has_visual_content:
                        content_pages += 1
                    if text_quality(text):
                        usable_pages += 1
                return content_pages > 0 and usable_pages / content_pages >= 0.6
        except Exception as exc:
            raise ParserUnavailableError(f"PDF 文本层检测失败：{exc}") from exc
