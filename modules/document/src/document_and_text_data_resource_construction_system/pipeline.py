from __future__ import annotations

import hashlib
import json
import mimetypes
import base64
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from document_and_text_data_resource_construction_system.extractors import RuleBasedExtractor
from document_and_text_data_resource_construction_system.models import DocumentMetadata, ResourcePackage
from document_and_text_data_resource_construction_system.parsers import AutoParser
from document_and_text_data_resource_construction_system.quality import QualityEvaluator
from document_and_text_data_resource_construction_system.cache import ParseCache
from document_and_text_data_resource_construction_system.parsers.fast import annotate_structure
from document_and_text_data_resource_construction_system.classification import (
    ClassificationOptions,
    DOCUMENT_TYPES,
    DocumentClassificationError,
    classify_document,
)


@dataclass
class PipelineOptions:
    engine: str = "auto"
    document_category: str = "auto"
    business_stage: str = "unspecified"
    source_system: str = "demo-upload"
    security_level: str = "internal"
    force_reparse: bool = False
    classification_base_url: str = ""
    classification_model: str = ""
    classification_api_key: str = ""


@dataclass
class BatchItemResult:
    """The isolated outcome for one file in a batch."""

    relative_path: str
    file_type: str
    status: str
    package: ResourcePackage | None = None
    run_dir: Path | None = None
    error: str = ""


@dataclass
class BatchProcessResult:
    items: list[BatchItemResult] = field(default_factory=list)

    @property
    def succeeded(self) -> list[BatchItemResult]:
        return [item for item in self.items if item.status == "success"]

    @property
    def failed(self) -> list[BatchItemResult]:
        return [item for item in self.items if item.status == "failed"]

    @property
    def skipped(self) -> list[BatchItemResult]:
        return [item for item in self.items if item.status == "skipped"]


class TextResourcePipeline:
    MAX_FILE_SIZE = 100 * 1024 * 1024

    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root.resolve()
        self.runs_root = self.project_root / "data" / "runs"
        self.parser = AutoParser()
        self.extractor = RuleBasedExtractor()
        self.quality = QualityEvaluator()
        self.cache = ParseCache(self.project_root / 'data' / 'cache')

    def process_batch(
        self,
        input_paths: str | Path | list[str | Path],
        options: PipelineOptions,
        progress=None,
    ) -> BatchProcessResult:
        """Recursively discover and sequentially parse files without fail-fast behavior."""
        discovered = self._discover_inputs(input_paths)
        result = BatchProcessResult()
        total = len(discovered)
        for index, (path, relative_path) in enumerate(discovered):
            suffix = path.suffix.lower()
            file_type = suffix[1:].upper() if suffix else "未知"
            if not self.parser.supports(path):
                result.items.append(BatchItemResult(
                    relative_path=relative_path,
                    file_type=file_type,
                    status="skipped",
                    error=f"不支持的文件类型：{suffix or '无扩展名'}",
                ))
                continue

            def item_progress(value, description=""):
                if not progress:
                    return
                fraction = float(value) if isinstance(value, (int, float)) else 0.0
                progress(
                    min(1.0, (index + max(0.0, min(fraction, 1.0))) / max(total, 1)),
                    f"{index + 1}/{total} {relative_path} · {description}".rstrip(" ·"),
                )

            try:
                if progress:
                    progress(index / max(total, 1), f"{index + 1}/{total} 正在解析 {relative_path}")
                staged_dir = None
                process_path = path
                if path.name.startswith("__grdir__"):
                    staged_dir = tempfile.TemporaryDirectory()
                    process_path = Path(staged_dir.name) / Path(relative_path).name
                    shutil.copy2(path, process_path)
                try:
                    package, run_dir = self.process(process_path, options, progress=item_progress)
                finally:
                    if staged_dir is not None:
                        staged_dir.cleanup()
                package.processing_info["source_relative_path"] = relative_path
                self._save(package, run_dir)
                result.items.append(BatchItemResult(
                    relative_path=relative_path,
                    file_type=file_type,
                    status="success",
                    package=package,
                    run_dir=run_dir,
                ))
            except Exception as exc:
                result.items.append(BatchItemResult(
                    relative_path=relative_path,
                    file_type=file_type,
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                ))
        if progress:
            progress(1, "批量结构化文本解析完成")
        return result

    def _discover_inputs(
        self, input_paths: str | Path | list[str | Path]
    ) -> list[tuple[Path, str]]:
        raw_paths = input_paths if isinstance(input_paths, list) else [input_paths]
        candidates: list[tuple[Path, str]] = []
        seen: set[Path] = set()
        for raw_path in raw_paths:
            path = Path(raw_path).resolve()
            if path.is_dir():
                directory_files = sorted(
                    (item for item in path.rglob("*") if item.is_file()),
                    key=lambda item: item.relative_to(path).as_posix().casefold(),
                )
                for item in directory_files:
                    resolved = item.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        label = (Path(path.name) / item.relative_to(path)).as_posix()
                        candidates.append((resolved, label))
            elif path.is_file() and path not in seen:
                seen.add(path)
                candidates.append((path, path.name))

        upload_paths: dict[str, str] = {}
        manifest_paths: set[Path] = set()
        for path, _ in candidates:
            manifest = self._read_upload_manifest(path)
            if manifest is not None:
                upload_paths.update(manifest)
                manifest_paths.add(path)

        discovered = []
        for path, default_label in candidates:
            if path in manifest_paths:
                continue
            label = upload_paths.get(path.name)
            if label is None:
                label = self._uploaded_relative_name(path.name)
                if label == path.name:
                    label = default_label
            discovered.append((path, label))
        return sorted(discovered, key=lambda item: item[1].casefold())

    def _read_upload_manifest(self, path: Path) -> dict[str, str] | None:
        prefix = "__grdir_manifest__"
        if not (path.name.startswith(prefix) and path.name.endswith(".json")):
            return None
        batch_id = path.name[len(prefix):-5]
        if not batch_id or not batch_id.isalnum() or len(batch_id) > 32:
            return None
        try:
            if path.stat().st_size > 2 * 1024 * 1024:
                return None
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            return None
        if not isinstance(payload, dict) or payload.get("version") != 1:
            return None
        files = payload.get("files")
        if not isinstance(files, dict):
            return None
        expected_prefix = f"__grdir__{batch_id}_"
        validated: dict[str, str] = {}
        for uploaded_name, relative_path in files.items():
            if not isinstance(uploaded_name, str) or not isinstance(relative_path, str):
                continue
            if Path(uploaded_name).name != uploaded_name or not uploaded_name.startswith(expected_prefix):
                continue
            normalized = relative_path.replace("\\", "/").lstrip("/")
            parts = Path(normalized).parts
            if normalized and ".." not in parts and not Path(normalized).is_absolute():
                validated[uploaded_name] = normalized
        return validated

    def _uploaded_relative_name(self, filename: str) -> str:
        prefix = "__grdir__"
        if not filename.startswith(prefix):
            return filename
        remainder = filename[len(prefix):]
        # Current browser folder upload name: batch-id + ordinal + original name.
        # The manifest normally restores the full relative path; this fallback
        # still restores the user-visible filename if the browser drops it.
        current_parts = remainder.split("_", 2)
        if (len(current_parts) == 3 and current_parts[0].isalnum()
                and len(current_parts[0]) <= 32 and current_parts[1].isdigit()):
            original_name = Path(current_parts[2]).name
            if original_name and original_name not in {".", ".."}:
                return original_name
        length_text, separator, payload = remainder.partition("_")
        if not separator or not length_text.isdigit():
            return filename
        encoded_length = int(length_text)
        encoded = payload[:encoded_length]
        if len(encoded) != encoded_length or len(payload) <= encoded_length:
            return filename
        try:
            padding = "=" * (-len(encoded) % 4)
            relative = base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return filename
        relative = relative.replace("\\", "/").lstrip("/")
        return relative if relative and ".." not in Path(relative).parts else filename

    def process(self, input_path: str | Path, options: PipelineOptions, progress=None) -> tuple[ResourcePackage, Path]:
        started = time.perf_counter()
        path = Path(input_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"文件不存在：{path}")
        size = path.stat().st_size
        if size > self.MAX_FILE_SIZE:
            raise ValueError("系统单文件大小限制为 100 MB。")

        sha256 = self._sha256(path)
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + sha256[:10] + '-' + uuid.uuid4().hex[:6]
        run_dir = self.runs_root / run_id
        original_dir = run_dir / "original"
        visual_dir = run_dir / "visuals"
        original_dir.mkdir(parents=True, exist_ok=False)
        safe_name = self._safe_filename(path.name)
        stored_original = original_dir / safe_name
        shutil.copy2(path, stored_original)

        engine = options.engine.lower().strip()
        effective_engine = self.parser.effective_engine(path, engine)
        cache_key = self.cache.key(sha256, path.suffix, effective_engine)
        cache_hit = False
        if progress:
            progress(0, '检查解析缓存')
        with self.cache.lock:
            parse_result = None if options.force_reparse else self.cache.load(cache_key, visual_dir)
            if parse_result is not None:
                cache_hit = True
            else:
                if progress:
                    parse_result = self.parser.parse(
                        stored_original, effective_engine, visual_dir, progress=progress
                    )
                else:
                    parse_result = self.parser.parse(
                        stored_original, effective_engine, visual_dir
                    )
                annotate_structure(parse_result.blocks)
                try:
                    self.cache.save(cache_key, parse_result)
                except OSError:
                    parse_result.warnings.append('缓存写入失败，本次解析结果仍可使用。')
        parse_seconds = time.perf_counter() - started
        category = options.document_category
        classification_started = time.perf_counter()
        if category == 'auto':
            if progress:
                progress(None, '正在使用大模型识别文档类型')
            try:
                classification = classify_document(
                    safe_name,
                    parse_result.markdown,
                    ClassificationOptions(
                        options.classification_base_url,
                        options.classification_model,
                        options.classification_api_key,
                    ),
                )
                category = classification['document_type']
                category_source = 'model'
            except (ValueError, DocumentClassificationError) as exc:
                classification = {
                    'document_type': '待识别',
                    'confidence': None,
                    'reason': str(exc),
                    'evidence': [],
                    'source': 'unavailable',
                    'review_status': 'classification_failed',
                }
                category = '待识别'
                category_source = 'unavailable'
                parse_result.warnings.append(
                    f'结构化文本已生成，但文档类型识别未完成：{exc}。请重新识别或手动指定固定文档类型后再进行语义抽取。'
                )
        else:
            if category not in DOCUMENT_TYPES:
                raise ValueError('手动文档类型不在允许的固定枚举中。')
            classification = {
                'document_type': category,
                'confidence': 1.0,
                'reason': '用户手动指定文档类型。',
                'evidence': [],
                'source': 'manual',
                'review_status': 'confirmed_by_user',
            }
            category_source = 'manual'
        classification_seconds = time.perf_counter() - classification_started
        document_id = f"doc-{sha256[:16]}"
        metadata = DocumentMetadata(
            document_id=document_id,
            filename=safe_name,
            sha256=sha256,
            media_type=mimetypes.guess_type(safe_name)[0] or "application/octet-stream",
            size_bytes=size,
            source_system=options.source_system.strip() or "demo-upload",
            business_stage=options.business_stage,
            security_level=options.security_level,
            document_category=category,
            parser_name=parse_result.parser_name,
            parser_version=parse_result.parser_version,
        )

        entities, relations = self.extractor.extract(
            document_id, parse_result.blocks, parse_result.markdown
        )
        issues, score, review_status = self.quality.evaluate(parse_result.blocks, entities, category)
        package = ResourcePackage(
            metadata=metadata,
            blocks=parse_result.blocks,
            markdown=parse_result.markdown,
            entities=entities,
            relations=relations,
            quality_issues=issues,
            quality_score=score,
            review_status=review_status,
            processing_warnings=parse_result.warnings,
            visual_paths=parse_result.visual_paths,
            processing_info={'cache_hit': cache_hit, 'cache_key': cache_key,
                             'category_source': category_source,
                             'classification': classification,
                             'classification_seconds': round(classification_seconds, 3),
                             'parse_seconds': round(parse_seconds, 3), 'routing': parse_result.raw_summary,
                             'total_seconds': round(time.perf_counter() - started, 3),
                             'target_seconds': 300, 'within_target': parse_seconds < 300},
        )
        if parse_seconds >= 300:
            package.processing_warnings.append('首次结构解析超过五分钟目标；请检查页数、扫描比例及 OCR 配置。')
        self._save(package, run_dir)
        if progress:
            progress(1, '结构化文本已完成')
        return package, run_dir

    def _save(self, package: ResourcePackage, run_dir: Path) -> None:
        (run_dir / "resource.json").write_text(
            json.dumps(package.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (run_dir / "document.md").write_text(package.markdown, encoding="utf-8")

    def _sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _safe_filename(self, name: str) -> str:
        allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.() ")
        cleaned = "".join(character if character in allowed or "\u4e00" <= character <= "\u9fff" else "_" for character in name)
        return cleaned[:180] or "document.bin"
