from __future__ import annotations

import re
import threading
from pathlib import Path

from document_and_text_data_resource_construction_system.models import BoundingBox, DocumentBlock, ParseResult
from document_and_text_data_resource_construction_system.parsers.base import ParserUnavailableError


def text_quality(text: str) -> bool:
    text = re.sub(r'[.·…]{3,}', '', text)
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return False
    bad = sum(c == '\ufffd' or '\ue000' <= c <= '\uf8ff' or ord(c) < 32 for c in chars)
    useful = sum(c.isalnum() for c in chars)
    # Dot leaders in tables of contents must not trigger expensive OCR.
    return bad / len(chars) < 0.02 and useful / len(chars) > 0.2


def block_kind(text: str) -> str:
    if len(text) < 100 and re.match(r'^(#{1,6}\s|第[一二三四五六七八九十\d]+[章节]|\d+(?:\.\d+)*[、.\s]\s*\S)', text):
        return 'title'
    if re.match(r'^[-*•]\s|^\([\d一二三四五六七八九十]+\)', text):
        return 'list_item'
    return 'text'


def annotate_structure(blocks):
    sections = []
    for block in blocks:
        if block.block_type == 'title':
            text = block.text.strip()
            markdown = re.match(r'^(#{1,6})\s', text)
            number = re.match(r'^(\d+(?:\.\d+)*)[.、\s]', text)
            level = block.attributes.get('heading_level') or (len(markdown[1]) if markdown else len(number[1].split('.')) if number else 1)
            block.attributes['heading_level'] = level
            while sections and sections[-1][0] >= level:
                sections.pop()
            sections.append((level, text))
        block.attributes['section_path'] = [title for _, title in sections]


class FastDocumentParser:
    """Native PDF blocks/tables first; mobile OCR only on unusable pages."""

    VERSION = '1.0.0'

    def __init__(self):
        self._ocr = None
        self._lock = threading.Lock()

    def _recognize(self, image):
        with self._lock:
            if self._ocr is None:
                try:
                    from paddleocr import PaddleOCR
                    self._ocr = PaddleOCR(
                        device='cpu', enable_mkldnn=False,
                        text_detection_model_name='PP-OCRv5_mobile_det',
                        text_recognition_model_name='PP-OCRv5_mobile_rec',
                        use_doc_orientation_classify=False, use_doc_unwarping=False,
                        use_textline_orientation=False,
                    )
                except Exception as exc:
                    raise ParserUnavailableError('快速 OCR 初始化失败，请检查 PaddleOCR 安装和模型下载。') from exc
            try:
                results = list(self._ocr.predict(image))
            except Exception as exc:
                raise ParserUnavailableError('快速 OCR 推理失败，可手动尝试精细解析。') from exc
        lines = []
        for result in results:
            payload = result.json
            payload = payload.get('res', payload)
            texts = payload.get('rec_texts', [])
            boxes = payload.get('rec_boxes', payload.get('rec_polys', []))
            scores = payload.get('rec_scores', [])
            for i, text in enumerate(texts):
                if str(text).strip():
                    lines.append((str(text).strip(), BoundingBox.from_value(boxes[i]) if i < len(boxes) else None,
                                  float(scores[i]) if i < len(scores) else None))
        return lines

    def parse(self, path: Path, visual_output_dir=None, progress=None):
        try:
            import pymupdf
        except ImportError as exc:
            raise ParserUnavailableError('快速解析需要安装 PyMuPDF。') from exc
        blocks = []
        routes = []
        warnings = []

        def add(page_no, text, bbox=None, confidence=None, kind=None, **attributes):
            blocks.append(DocumentBlock(f'p{page_no}-b{len(blocks)+1}', page_no,
                                        kind or block_kind(text), text, bbox, confidence,
                                        len(blocks), attributes))

        def add_ocr(page_no, lines, scale=1, unit='pixel'):
            normalized = []
            for text, box, score in lines:
                if box:
                    box = BoundingBox(*(v / scale for v in (box.x0, box.y0, box.x1, box.y1)))
                normalized.append((text, box, score))
            positioned = sorted((v for v in normalized if v[1]), key=lambda v: (v[1].y0, v[1].x0))
            rows = []
            for item in positioned:
                box = item[1]
                if rows and abs((box.y0+box.y1)/2 - sum((v[1].y0+v[1].y1)/2 for v in rows[-1])/len(rows[-1])) < max(4, (box.y1-box.y0)*0.5):
                    rows[-1].append(item)
                else:
                    rows.append([item])
            rows = [sorted(row, key=lambda v: v[1].x0) for row in rows]
            used = set()
            i = 0
            while i < len(rows):
                row = rows[i]; end = i+1
                if len(row) >= 2:
                    while end < len(rows) and len(rows[end]) == len(row) and all(abs(a[1].x0-b[1].x0) < 25/scale for a,b in zip(row, rows[end])) and rows[end][0][1].y0 - rows[end-1][0][1].y1 < 50/scale:
                        end += 1
                if end-i >= 3 and len(row) >= 2:
                    group = [item for r in rows[i:end] for item in r]
                    cells = [[v[0] for v in r] for r in rows[i:end]]
                    text_rows = ['| ' + ' | '.join(c.replace('|', '\\|') for c in r) + ' |' for r in cells]
                    text_rows.insert(1, '| ' + ' | '.join(['---']*len(row)) + ' |')
                    boxes = [v[1] for v in group]
                    box = BoundingBox(min(b.x0 for b in boxes), min(b.y0 for b in boxes), max(b.x1 for b in boxes), max(b.y1 for b in boxes))
                    scores = [v[2] for v in group if v[2] is not None]
                    add(page_no, '\n'.join(text_rows), box, min(scores) if scores else None, kind='table', cells=cells,
                        coordinate_unit=unit, structure_source='ocr_alignment_heuristic', header_inferred=True)
                    used.update(id(v) for v in group)
                    i = end
                else:
                    i += 1
            for item in normalized:
                if id(item) not in used:
                    add(page_no, item[0], item[1], item[2], coordinate_unit=unit, structure_source='ocr_line')

        if path.suffix.lower() == '.pdf':
            with pymupdf.open(path) as doc:
                for index, page in enumerate(doc):
                    if progress:
                        progress(index / max(len(doc), 1), f'解析第 {index+1}/{len(doc)} 页')
                    text = page.get_text()
                    if text_quality(text):
                        routes.append({'page': index+1, 'route': 'native'})
                        table_rects = []
                        try:
                            for table in page.find_tables().tables:
                                cells = table.extract()
                                rows = ['| ' + ' | '.join((str(c or '').replace('\n', ' ').replace('|', '\\|')) for c in row) + ' |' for row in cells]
                                if rows:
                                    rows.insert(1, '| ' + ' | '.join('---' for _ in cells[0]) + ' |')
                                    add(index+1, '\n'.join(rows), BoundingBox.from_value(table.bbox), kind='table', cells=cells)
                                    table_rects.append(pymupdf.Rect(table.bbox))
                        except Exception:
                            warnings.append(f'第 {index+1} 页简单表格检测失败，保留文本区块。')
                        for item in page.get_text('blocks', sort=True):
                            if item[6] != 0 or not item[4].strip():
                                continue
                            rect = pymupdf.Rect(item[:4])
                            if any((rect & t).get_area() > rect.get_area() * 0.8 for t in table_rects):
                                continue
                            add(index+1, item[4].strip(), BoundingBox.from_value(item[:4]))
                    else:
                        # Truly blank pages need neither OCR nor artificial text blocks.
                        drawings = page.get_drawings()
                        only_rules = all(min(d['rect'].width, d['rect'].height) < 2 for d in drawings)
                        if not text.strip() and not page.get_images() and only_rules:
                            routes.append({'page': index+1, 'route': 'blank'})
                            continue
                        routes.append({'page': index+1, 'route': 'ocr'})
                        import numpy as np
                        pix = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False, colorspace=pymupdf.csRGB)
                        image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)[:, :, ::-1].copy()
                        lines = self._recognize(image)
                        if not lines:
                            raise ParserUnavailableError(f'第 {index+1} 页快速 OCR 未识别到文本，未缓存不完整结果；请检查页面或使用精细解析。')
                        add_ocr(index+1, lines, 1.5, 'pdf_point')
        else:
            if path.suffix.lower() in {'.tif', '.tiff'}:
                import numpy as np
                from PIL import Image, ImageSequence
                with Image.open(path) as image:
                    for index, frame in enumerate(ImageSequence.Iterator(image)):
                        if progress:
                            progress(index / max(getattr(image, 'n_frames', 1), 1), f'OCR 第 {index+1} 帧')
                        routes.append({'page': index+1, 'route': 'ocr'})
                        lines = self._recognize(np.asarray(frame.convert('RGB'))[:, :, ::-1].copy())
                        if not lines:
                            raise ParserUnavailableError(f'第 {index+1} 帧未识别到文本，未缓存不完整结果。')
                        add_ocr(index+1, lines)
            else:
                routes.append({'page': 1, 'route': 'ocr'})
                lines = self._recognize(str(path))
                if not lines:
                    raise ParserUnavailableError('图片 OCR 未识别到文本；请检查清晰度或使用精细解析。')
                add_ocr(1, lines)

        # Native tables are detected before text; restore geometric reading order.
        blocks.sort(key=lambda b: (b.page_number, b.bbox.y0 if b.bbox else 0, b.bbox.x0 if b.bbox else 0))
        for i, block in enumerate(blocks):
            block.block_id = f'p{block.page_number}-b{i+1}'
            block.reading_order = i
        if any(r['route'] == 'ocr' for r in routes):
            warnings.append('快速 OCR 保留文本行和坐标；扫描件复杂表格及跨栏结构不保证完整，可手动选择精细解析。')
        if not blocks:
            warnings.append('未提取到有效内容。')
        return ParseResult('fast-document-parser', self.VERSION, blocks,
                           '\n\n'.join(('## ' if b.block_type == 'title' else '') + b.text for b in blocks),
                           warnings=warnings, raw_summary={'page_routes': routes, 'page_count': len(routes)})
