from __future__ import annotations

import html
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from document_and_text_data_resource_construction_system.models import DocumentBlock, ParseResult
from document_and_text_data_resource_construction_system.parsers.fast import block_kind
from document_and_text_data_resource_construction_system.parsers.base import (
    DocumentParser,
    ParserUnavailableError,
    UnsupportedDocumentError,
)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.blocks = []
        self.buffer = []
        self.kind = 'text'
        self.skip = 0
        self.table = None
        self.row = None

    def flush(self):
        text = ''.join(self.buffer).strip()
        if text:
            self.blocks.append((self.kind, text, {}))
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'style'}:
            self.skip += 1
        if self.skip:
            return
        if tag == 'table':
            self.flush(); self.table = []
        elif tag == 'tr' and self.table is not None:
            self.row = []
        elif tag in {'td', 'th'} and self.table is not None:
            self.buffer = []
        elif tag == 'br':
            self.buffer.append('\n')
        elif self.table is None and tag in {'p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}:
            self.flush()
            self.kind = 'title' if tag.startswith('h') else 'list_item' if tag == 'li' else 'text'

    def handle_endtag(self, tag):
        if tag in {'script', 'style'}:
            self.skip = max(0, self.skip-1)
            return
        if self.skip:
            return
        if tag in {'td', 'th'} and self.row is not None:
            self.row.append(''.join(self.buffer).strip()); self.buffer = []
        elif tag == 'tr' and self.table is not None and self.row is not None:
            self.table.append(self.row); self.row = None
        elif tag == 'table' and self.table is not None:
            if self.table and max(map(len, self.table)):
                width = max(map(len, self.table))
                cells = [row + ['']*(width-len(row)) for row in self.table]
                rows = ['| ' + ' | '.join(c.replace('\n', ' ').replace('|', '\\|') for c in row) + ' |' for row in cells]
                rows.insert(1, '| ' + ' | '.join(['---']*width) + ' |')
                self.blocks.append(('table', '\n'.join(rows), {'cells': cells}))
            self.table, self.buffer = None, []
        elif self.table is None and tag in {'p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}:
            self.flush(); self.kind = 'text'

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        self.buffer.append(data)
        text = data.strip()
        if text:
            self.parts.append(text)


class NativeTextParser(DocumentParser):
    """Lightweight parser for electronic documents with accessible text."""

    TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json"}
    HTML_EXTENSIONS = {".html", ".htm"}
    SUPPORTED = TEXT_EXTENSIONS | HTML_EXTENSIONS | {".docx", ".pdf"}

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUPPORTED

    def parse(self, path: Path, visual_output_dir: Path | None = None) -> ParseResult:
        suffix = path.suffix.lower()
        if suffix in self.TEXT_EXTENSIONS:
            text = path.read_text(encoding="utf-8", errors="replace")
        elif suffix in self.HTML_EXTENSIONS:
            parser = _HTMLTextExtractor()
            parser.feed(path.read_text(encoding="utf-8", errors="replace"))
            parser.flush()
            blocks = [DocumentBlock(f'p1-b{i+1}', 1, kind, text, reading_order=i, attributes=attrs)
                      for i, (kind, text, attrs) in enumerate(parser.blocks)]
            return ParseResult('native-html-parser', '0.2.0', blocks,
                               '\n\n'.join(('## ' if b.block_type == 'title' else '') + b.text for b in blocks),
                               warnings=['HTML 页码为文档顺序占位；不支持复杂合并单元格。'])
        elif suffix == ".docx":
            return self._parse_docx(path)
        elif suffix == ".pdf":
            text = self._read_pdf(path)
        else:
            raise UnsupportedDocumentError(f"轻量解析器不支持 {suffix or '未知格式'}")

        blocks = self._text_to_blocks(text)
        warnings: list[str] = []
        if suffix == ".pdf":
            warnings.append("轻量模式只读取 PDF 文本层，不执行扫描件 OCR、版面检测或表格恢复。")
        if not blocks:
            warnings.append("未提取到可用文本；扫描件应安装并使用 PP-StructureV3。")
        markdown = "\n\n".join(block.text for block in blocks)
        return ParseResult(
            parser_name="native-text-parser",
            parser_version="0.2.0",
            blocks=blocks,
            markdown=markdown,
            warnings=warnings,
            raw_summary={"block_count": len(blocks), "source_type": suffix},
        )

    def _read_docx(self, path: Path) -> str:
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        paragraphs: list[str] = []
        for paragraph in root.iter(namespace + "p"):
            text = "".join(node.text or "" for node in paragraph.iter(namespace + "t"))
            if text.strip():
                paragraphs.append(text.strip())
        return "\n".join(paragraphs)

    def _parse_docx(self, path: Path) -> ParseResult:
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read('word/document.xml'))
        blocks = []
        for node in root.find(ns + 'body'):
            attrs = {'location_type': 'document_order', 'page_number_estimated': True}
            if node.tag == ns + 'tbl':
                cells = [[ '\n'.join(''.join(t.text or '' for t in para.iter(ns + 't')) for para in cell.iter(ns + 'p')) for cell in row.findall(ns + 'tc')]
                         for row in node.findall(ns + 'tr')]
                if not cells:
                    continue
                width = max(map(len, cells))
                cells = [row + [''] * (width-len(row)) for row in cells]
                rows = ['| ' + ' | '.join(c.replace('|', '\\|') for c in row) + ' |' for row in cells]
                rows.insert(1, '| ' + ' | '.join(['---']*width) + ' |')
                text, kind = '\n'.join(rows), 'table'
                attrs['cells'] = cells
            elif node.tag == ns + 'p':
                text = ''.join(t.text or '' for t in node.iter(ns + 't')).strip()
                if not text:
                    continue
                style = node.find('.//' + ns + 'pStyle')
                name = style.get(ns + 'val', '') if style is not None else ''
                kind = 'title' if 'heading' in name.lower() or '标题' in name else block_kind(text)
                attrs['paragraph_style'] = name
                heading = re.search(r'heading\s*(\d)|标题\s*(\d)', name, re.IGNORECASE)
                if heading:
                    attrs['heading_level'] = int(heading.group(1) or heading.group(2))
                if node.find('.//' + ns + 'numPr') is not None:
                    kind = 'list_item'
            else:
                continue
            blocks.append(DocumentBlock(f'p1-b{len(blocks)+1}', 1, kind, text, reading_order=len(blocks), attributes=attrs))
        return ParseResult('native-docx-parser', '0.2.0', blocks,
                           '\n\n'.join(('## ' if b.block_type == 'title' else '') + b.text for b in blocks),
                           warnings=['DOCX 保留文档顺序、标题和表格；页码未经过排版计算，以区块编号定位。'])

    def _read_pdf(self, path: Path) -> str:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ParserUnavailableError("读取 PDF 文本层需要安装 pypdf。") from exc
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            pages.append(f"[PAGE {index}]\n{page.extract_text() or ''}")
        return "\n".join(pages)

    def _text_to_blocks(self, text: str) -> list[DocumentBlock]:
        text = html.unescape(text).replace("\r\n", "\n").replace("\r", "\n")
        raw_parts = re.split(r"\n\s*\n|\n(?=\[PAGE \d+\])", text)
        blocks: list[DocumentBlock] = []
        page_number = 1
        for raw in raw_parts:
            part = raw.strip()
            if not part:
                continue
            page_match = re.match(r"\[PAGE (\d+)\]\s*", part)
            if page_match:
                page_number = int(page_match.group(1))
                part = part[page_match.end():].strip()
                if not part:
                    continue
            lines = [line.strip() for line in part.splitlines() if line.strip()]
            index = 0
            while index < len(lines):
                line = lines[index]
                index += 1
                table_lines = []
                if line.startswith('|'):
                    table_lines.append(line)
                    while index < len(lines) and lines[index].startswith('|'):
                        table_lines.append(lines[index]); index += 1
                    line = '\n'.join(table_lines)
                block_type = block_kind(line)
                if len(table_lines) >= 2:
                    block_type = 'table'
                blocks.append(
                    DocumentBlock(
                        block_id=f"p{page_number}-b{len(blocks) + 1}",
                        page_number=page_number,
                        block_type=block_type,
                        text=line,
                        reading_order=len(blocks),
                    )
                )
        return blocks
