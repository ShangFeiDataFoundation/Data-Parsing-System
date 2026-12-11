from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from document_and_text_data_resource_construction_system.models import BoundingBox, DocumentBlock, ParseResult
from document_and_text_data_resource_construction_system.parsers.base import DocumentParser, ParserUnavailableError


class PPStructureV3Parser(DocumentParser):
    SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUPPORTED

    def parse(self, path: Path, visual_output_dir: Path | None = None) -> ParseResult:
        try:
            from paddleocr import PPStructureV3
            import paddleocr
        except ImportError as exc:
            raise ParserUnavailableError(
                "PP-StructureV3 未安装。请执行：python -m pip install -r requirements-paddle.txt"
            ) from exc

        try:
            pipeline = PPStructureV3(
                device="cpu",
                # PaddleOCR 3.7 enables MKL-DNN by default. On some Windows
                # CPUs its oneDNN executor cannot run PP-DocLayout attributes,
                # so use the portable Paddle CPU execution path for the demo.
                enable_mkldnn=False,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                # Keep layout/OCR/table recognition enabled, but avoid loading
                # specialist models that are unnecessary for this CPU demo.
                use_formula_recognition=False,
                use_seal_recognition=False,
                use_chart_recognition=False,
                use_region_detection=False,
            )
            outputs = pipeline.predict(input=str(path))
        except Exception as exc:
            raise ParserUnavailableError(f"PP-StructureV3 初始化或推理失败：{exc}") from exc

        blocks: list[DocumentBlock] = []
        markdown_pages: list[str] = []
        warnings: list[str] = []
        visual_paths: list[str] = []
        raw_pages: list[dict[str, Any]] = []

        if visual_output_dir:
            visual_output_dir.mkdir(parents=True, exist_ok=True)

        for page_offset, result in enumerate(outputs, start=1):
            payload = self._result_json(result)
            raw_pages.append(self._compact_summary(payload))
            page_index = payload.get("page_index")
            page_number = (
                int(page_index) + 1
                if isinstance(page_index, (int, float, str)) and str(page_index).strip()
                else page_offset
            )
            page_blocks = self._extract_layout_blocks(payload, page_number, len(blocks))
            if not page_blocks:
                page_blocks = self._extract_ocr_blocks(payload, page_number, len(blocks))
                if page_blocks:
                    warnings.append(f"第 {page_number} 页未发现版面块，已回退到 OCR 行。")
            blocks.extend(page_blocks)

            markdown = self._result_markdown(result)
            if markdown:
                markdown_pages.append(markdown)

            if visual_output_dir and hasattr(result, "save_to_img"):
                try:
                    before = set(visual_output_dir.rglob("*.png"))
                    result.save_to_img(save_path=str(visual_output_dir))
                    after = set(visual_output_dir.rglob("*.png"))
                    visual_paths.extend(str(item) for item in sorted(after - before))
                except Exception as exc:
                    warnings.append(f"第 {page_number} 页可视化保存失败：{exc}")

        if not markdown_pages:
            markdown_pages = [self._blocks_to_markdown(blocks)]

        version = getattr(paddleocr, "__version__", "unknown")
        return ParseResult(
            parser_name="PP-StructureV3",
            parser_version=str(version),
            blocks=blocks,
            markdown="\n\n---\n\n".join(markdown_pages),
            warnings=warnings,
            visual_paths=visual_paths,
            raw_summary={"pages": raw_pages, "block_count": len(blocks)},
        )

    def _result_json(self, result: Any) -> dict[str, Any]:
        payload = getattr(result, "json", {})
        if callable(payload):
            payload = payload()
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            return {}
        if isinstance(payload.get("res"), dict):
            return payload["res"]
        return payload

    def _result_markdown(self, result: Any) -> str:
        value = getattr(result, "markdown", {})
        if callable(value):
            value = value()
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            text = value.get("markdown_texts", "")
            if isinstance(text, list):
                return "\n".join(str(item) for item in text)
            return str(text or "")
        return ""

    def _extract_layout_blocks(
        self, payload: dict[str, Any], page_number: int, offset: int
    ) -> list[DocumentBlock]:
        candidates = self._find_lists(payload, {"parsing_res_list", "layout_parsing_result"})
        for candidate in candidates:
            if not candidate or not all(isinstance(item, dict) for item in candidate):
                continue
            if not any("block_content" in item or "block_label" in item for item in candidate):
                continue
            blocks: list[DocumentBlock] = []
            for index, item in enumerate(candidate, start=1):
                text = str(item.get("block_content") or item.get("text") or "").strip()
                if not text:
                    continue
                bbox = BoundingBox.from_value(
                    item.get("block_bbox") or item.get("bbox") or item.get("coordinate")
                )
                confidence = item.get("block_score", item.get("score"))
                block_order = item.get("block_order")
                blocks.append(
                    DocumentBlock(
                        block_id=f"p{page_number}-b{offset + len(blocks) + 1}",
                        page_number=page_number,
                        block_type=str(item.get("block_label") or item.get("label") or "text"),
                        text=text,
                        bbox=bbox,
                        confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
                        reading_order=(
                            int(block_order)
                            if isinstance(block_order, (int, float, str))
                            and str(block_order).strip()
                            else index
                        ),
                        attributes={
                            key: item[key]
                            for key in ("seg_start_flag", "seg_end_flag", "index")
                            if key in item
                        },
                    )
                )
            if blocks:
                return blocks
        return []

    def _extract_ocr_blocks(
        self, payload: dict[str, Any], page_number: int, offset: int
    ) -> list[DocumentBlock]:
        ocr_nodes = self._find_dicts(payload, "overall_ocr_res") or [payload]
        for node in ocr_nodes:
            texts = node.get("rec_texts")
            boxes = node.get("rec_boxes") or node.get("rec_polys")
            scores = node.get("rec_scores") or []
            if not isinstance(texts, list):
                continue
            blocks = []
            for index, text in enumerate(texts):
                clean = str(text).strip()
                if not clean:
                    continue
                bbox = BoundingBox.from_value(boxes[index]) if isinstance(boxes, list) and index < len(boxes) else None
                score = scores[index] if isinstance(scores, list) and index < len(scores) else None
                blocks.append(
                    DocumentBlock(
                        block_id=f"p{page_number}-b{offset + len(blocks) + 1}",
                        page_number=page_number,
                        block_type="ocr_line",
                        text=clean,
                        bbox=bbox,
                        confidence=float(score) if isinstance(score, (int, float)) else None,
                        reading_order=index,
                    )
                )
            if blocks:
                return blocks
        return []

    def _find_lists(self, value: Any, keys: set[str]) -> list[list[Any]]:
        found: list[list[Any]] = []
        if isinstance(value, dict):
            for key, child in value.items():
                if key in keys and isinstance(child, list):
                    found.append(child)
                found.extend(self._find_lists(child, keys))
        elif isinstance(value, list):
            for child in value:
                found.extend(self._find_lists(child, keys))
        return found

    def _find_dicts(self, value: Any, key_name: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(value, dict):
            for key, child in value.items():
                if key == key_name and isinstance(child, dict):
                    found.append(child)
                found.extend(self._find_dicts(child, key_name))
        elif isinstance(value, list):
            for child in value:
                found.extend(self._find_dicts(child, key_name))
        return found

    def _compact_summary(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "page_index": payload.get("page_index"),
            "width": payload.get("width"),
            "height": payload.get("height"),
            "model_settings": payload.get("model_settings", {}),
        }

    def _blocks_to_markdown(self, blocks: Iterable[DocumentBlock]) -> str:
        parts = []
        for block in blocks:
            if block.block_type.lower() in {"title", "doc_title", "header"}:
                parts.append(f"## {block.text}")
            else:
                parts.append(block.text)
        return "\n\n".join(parts)
