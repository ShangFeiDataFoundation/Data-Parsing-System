from __future__ import annotations

import json
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from document_and_text_data_resource_construction_system.classification import (  # noqa: E402
    DOCUMENT_TYPES,
    DocumentClassificationError,
    test_model_connection,
)
from document_and_text_data_resource_construction_system.document_resource import (  # noqa: E402
    write_document_resource,
)
from document_and_text_data_resource_construction_system.history import DocumentHistory  # noqa: E402
from document_and_text_data_resource_construction_system.pipeline import (  # noqa: E402
    PipelineOptions,
    TextResourcePipeline,
)
from document_and_text_data_resource_construction_system.semantic import (  # noqa: E402
    ModelOptions,
    SemanticExtractionError,
    extract_semantics,
)
from document_and_text_data_resource_construction_system.semantic_graph import graph_payload  # noqa: E402
from document_and_text_data_resource_construction_system.semantic_view import (  # noqa: E402
    semantic_view_payload,
)
from document_and_text_data_resource_construction_system.ui import (  # noqa: E402
    DEFAULT_API_BASE_URL,
    DEFAULT_MODEL_NAME,
    MASKED_API_KEY,
    RuntimeModelConfig,
)


STATIC_DIR = Path(__file__).resolve().parent / "static"
UPLOAD_ROOT = PROJECT_ROOT / "data" / "web-uploads"
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

MAX_FILES = 200
MAX_FILE_BYTES = 100 * 1024 * 1024

ENGINE_CHOICES = (
    {"value": "auto", "label": "自动分流（MarkItDown＋扫描件 OCR）"},
    {"value": "markitdown", "label": "MarkItDown（快速转 Markdown）"},
    {"value": "fast", "label": "快速解析（逐页文本层＋轻量 OCR）"},
    {"value": "pp-structurev3", "label": "PP-StructureV3（图片/PDF 版面识别）"},
    {"value": "native", "label": "原生轻量解析"},
)
BUSINESS_STAGE_CHOICES = (
    {"value": "unspecified", "label": "未指定"},
    {"value": "design", "label": "设计"},
    {"value": "manufacturing", "label": "制造"},
    {"value": "test", "label": "试验"},
    {"value": "operation", "label": "运行"},
    {"value": "maintenance", "label": "维修"},
)

DOWNLOAD_FILES = {
    "document.md",
    "resource.json",
    "semantic.json",
    "semantic.partial.json",
    "document-resource.json",
    "document-resource.partial.json",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_name(name: str) -> str:
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.() ")
    cleaned = "".join(
        character
        if character in allowed or "\u4e00" <= character <= "\u9fff"
        else "_"
        for character in Path(name).name
    )
    return cleaned[:180] or "document.bin"


def _normalise_relative_path(raw_path: str | None, fallback: str) -> str:
    candidate = (raw_path or fallback).replace("\\", "/").strip().lstrip("/")
    parts = [
        part
        for part in candidate.split("/")
        if part and part not in {".", ".."}
    ]
    return "/".join(parts) or _safe_name(fallback)


def _public_task(task: dict[str, Any]) -> dict[str, Any]:
    return dict(task)


def _semantic_status(package: Any) -> str:
    semantic = package.semantic_json if package is not None else None
    if isinstance(semantic, dict) and semantic.get("schema_version") == "3.0":
        return (
            "complete"
            if semantic.get("completion_status") == "complete"
            else "partial"
        )
    return "pending"


class DocumentService:
    def __init__(self) -> None:
        self.pipeline = TextResourcePipeline(PROJECT_ROOT)
        self.history = DocumentHistory(PROJECT_ROOT)
        self.runtime_model_config = RuntimeModelConfig(
            PROJECT_ROOT / "data" / ".runtime" / "daily-model-config.json"
        )
        self.jobs: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.lock = threading.RLock()
        self.parse_executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="document-parse"
        )
        self.semantic_executor = ThreadPoolExecutor(
            max_workers=5, thread_name_prefix="document-semantic"
        )

    def create_job(
        self,
        upload_dir: Path,
        *,
        engine: str,
        category: str,
        business_stage: str,
        force_reparse: bool,
        file_count: int,
    ) -> dict[str, Any]:
        job_id = f"job-{uuid.uuid4().hex[:16]}"
        job = {
            "id": job_id,
            "status": "queued",
            "stage": "等待解析",
            "progress": 0.0,
            "message": f"已接收 {file_count} 个文件",
            "created_at": _now(),
            "updated_at": _now(),
            "items": [],
            "error": None,
            "options": {
                "engine": engine,
                "category": category,
                "business_stage": business_stage,
                "force_reparse": force_reparse,
            },
        }
        with self.lock:
            self.jobs[job_id] = job
        base_url, model, api_key = self.runtime_model_config.resolve(
            DEFAULT_API_BASE_URL, DEFAULT_MODEL_NAME, ""
        )
        options = PipelineOptions(
            engine=engine,
            document_category=category,
            business_stage=business_stage,
            source_system="统一门户上传",
            force_reparse=force_reparse,
            classification_base_url=base_url,
            classification_model=model,
            classification_api_key=api_key,
        )
        self.parse_executor.submit(self._run_parse_job, job_id, upload_dir, options)
        return self.get_job(job_id)

    def _update_job(self, job_id: str, **fields: Any) -> None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return
            job.update(fields)
            job["updated_at"] = _now()

    def _run_parse_job(
        self, job_id: str, upload_dir: Path, options: PipelineOptions
    ) -> None:
        self._update_job(job_id, status="running", stage="结构解析")

        def progress(value: Any, description: str = "") -> None:
            fraction = value if isinstance(value, (int, float)) else 0.0
            self._update_job(
                job_id,
                progress=round(max(0.0, min(float(fraction), 1.0)) * 100, 1),
                message=description or "正在解析文档",
            )

        try:
            result = self.pipeline.process_batch(upload_dir, options, progress=progress)
            items = []
            for item in result.items:
                run_id = item.run_dir.name if item.run_dir else None
                classification = (
                    item.package.processing_info.get("classification", {})
                    if item.package is not None
                    else {}
                )
                items.append(
                    {
                        "filename": Path(item.relative_path).name,
                        "relative_path": item.relative_path,
                        "file_type": item.file_type,
                        "document_type": (
                            classification.get("document_type")
                            or (
                                item.package.metadata.document_category
                                if item.package is not None
                                else "—"
                            )
                        ),
                        "status": item.status,
                        "error": item.error,
                        "run_id": run_id,
                        "semantic_status": _semantic_status(item.package),
                        "semantic_error": "",
                    }
                )
            succeeded = sum(item["status"] == "success" for item in items)
            failed = sum(item["status"] == "failed" for item in items)
            skipped = sum(item["status"] == "skipped" for item in items)
            message = (
                f"解析完成：成功 {succeeded} 个，失败 {failed} 个，跳过 {skipped} 个。"
            )
            self._update_job(
                job_id,
                status="complete",
                stage="解析完成",
                progress=100.0,
                message=message,
                items=items,
            )
        except Exception as exc:
            self._update_job(
                job_id,
                status="failed",
                stage="解析失败",
                message=f"{type(exc).__name__}: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError("解析任务不存在")
            return json.loads(json.dumps(job, ensure_ascii=False))

    def load_run(self, run_id: str) -> tuple[Any, Path]:
        return self.history.load(run_id)

    def run_detail(self, run_id: str) -> dict[str, Any]:
        package, run_dir = self.load_run(run_id)
        semantic = package.semantic_json
        if isinstance(semantic, dict) and semantic.get("schema_version") == "3.0":
            filename = (
                "document-resource.partial.json"
                if semantic.get("completion_status") == "partial"
                else "document-resource.json"
            )
            target = run_dir / filename
            if not target.is_file():
                try:
                    target = write_document_resource(
                        package, semantic, run_dir, filename
                    )
                except (OSError, ValueError, TypeError):
                    target = None
        else:
            target = None

        available = {
            filename
            for filename in DOWNLOAD_FILES
            if (run_dir / filename).is_file()
        }
        classification = package.processing_info.get("classification", {})
        return {
            "run_id": run_id,
            "metadata": asdict(package.metadata),
            "classification": classification,
            "parser": {
                "name": package.metadata.parser_name,
                "version": package.metadata.parser_version,
                "parse_seconds": package.processing_info.get("parse_seconds"),
                "cache_hit": package.processing_info.get("cache_hit", False),
            },
            "counts": {
                "blocks": len(package.blocks),
                "entities": len(package.entities),
                "relations": len(package.relations),
                "quality_issues": len(package.quality_issues),
            },
            "quality": {
                "score": package.quality_score,
                "review_status": package.review_status,
                "warnings": package.processing_warnings,
            },
            "markdown": package.markdown,
            "semantic": semantic,
            "semantic_status": _semantic_status(package),
            "semantic_view": semantic_view_payload(package, semantic),
            "graph": graph_payload(package, semantic),
            "final_resource": (
                f"/api/v1/runs/{run_id}/files/{target.name}" if target else None
            ),
            "downloads": [
                {
                    "name": filename,
                    "url": f"/api/v1/runs/{run_id}/files/{filename}",
                }
                for filename in sorted(available)
            ],
        }

    def start_semantic_task(self, run_id: str) -> dict[str, Any]:
        task_id = f"semantic-{uuid.uuid4().hex[:16]}"
        task = {
            "id": task_id,
            "type": "semantic",
            "status": "queued",
            "progress": 0.0,
            "message": "等待语义抽取",
            "total": 1,
            "completed": 0,
            "run_id": run_id,
            "result": None,
            "error": None,
            "created_at": _now(),
            "updated_at": _now(),
        }
        with self.lock:
            self.tasks[task_id] = task
        credentials = self._resolved_credentials()
        self.semantic_executor.submit(
            self._run_semantic_task, task_id, [run_id], credentials
        )
        return self.get_task(task_id)

    def start_batch_semantic_task(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id)
        run_ids = [
            item["run_id"]
            for item in job["items"]
            if item.get("status") == "success"
            and item.get("run_id")
            and item.get("semantic_status") != "complete"
        ]
        if not run_ids:
            raise ValueError("没有需要继续提取业务语义的文档。")
        task_id = f"semantic-{uuid.uuid4().hex[:16]}"
        task = {
            "id": task_id,
            "type": "batch-semantic",
            "status": "queued",
            "progress": 0.0,
            "message": f"等待处理 {len(run_ids)} 篇文档",
            "total": len(run_ids),
            "completed": 0,
            "job_id": job_id,
            "result": None,
            "error": None,
            "created_at": _now(),
            "updated_at": _now(),
        }
        with self.lock:
            self.tasks[task_id] = task
        credentials = self._resolved_credentials()
        self.semantic_executor.submit(
            self._run_semantic_task, task_id, run_ids, credentials
        )
        return self.get_task(task_id)

    def _resolved_credentials(self) -> tuple[str, str, str]:
        base_url, model, api_key = self.runtime_model_config.resolve(
            DEFAULT_API_BASE_URL, DEFAULT_MODEL_NAME, ""
        )
        if not api_key:
            raise ValueError("请先在模型设置中配置并测试 API 密钥。")
        return base_url, model, api_key

    def _update_task(self, task_id: str, **fields: Any) -> None:
        with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                return
            task.update(fields)
            task["updated_at"] = _now()

    def get_task(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                raise KeyError("语义任务不存在")
            return _public_task(json.loads(json.dumps(task, ensure_ascii=False)))

    def _run_semantic_task(
        self,
        task_id: str,
        run_ids: list[str],
        credentials: tuple[str, str, str],
    ) -> None:
        total = len(run_ids)
        self._update_task(
            task_id,
            status="running",
            message=f"开始提取 {total} 篇文档",
        )
        succeeded = 0
        partial = 0
        failed = 0
        results: list[dict[str, Any]] = []

        def extract_one(run_id: str) -> dict[str, Any]:
            return self._extract_one_run(run_id, credentials)

        with ThreadPoolExecutor(
            max_workers=min(4, total), thread_name_prefix="document-semantic-item"
        ) as executor:
            futures = {executor.submit(extract_one, run_id): run_id for run_id in run_ids}
            for completed, future in enumerate(as_completed(futures), start=1):
                run_id = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {
                        "run_id": run_id,
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                results.append(result)
                if result["status"] == "complete":
                    succeeded += 1
                elif result["status"] == "partial":
                    partial += 1
                else:
                    failed += 1
                self._set_semantic_status(
                    run_id,
                    result["status"],
                    result.get("error", ""),
                )
                self._update_task(
                    task_id,
                    completed=completed,
                    progress=round(completed / max(total, 1) * 100, 1),
                    message=(
                        f"已处理 {completed}/{total} 篇，成功 {succeeded} 篇，"
                        f"部分完成 {partial} 篇，失败 {failed} 篇"
                    ),
                )

        final_status = "failed" if failed == total else "complete"
        self._update_task(
            task_id,
            status=final_status,
            progress=100.0,
            message=(
                f"语义提取完成：成功 {succeeded} 篇，部分完成 {partial} 篇，失败 {failed} 篇。"
            ),
            result=results,
        )

    def _extract_one_run(
        self,
        run_id: str,
        credentials: tuple[str, str, str],
    ) -> dict[str, Any]:
        package, run_dir = self.history.load(run_id)
        base_url, model, api_key = credentials
        source_path = run_dir / "resource.json"
        source_resource = json.loads(source_path.read_text(encoding="utf-8"))
        try:
            semantic = extract_semantics(
                package,
                ModelOptions(base_url, model, api_key, True),
                checkpoint_dir=run_dir / "semantic_batches",
                source_resource=source_resource,
            )
            (run_dir / "semantic.json").write_text(
                json.dumps(semantic, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            package.semantic_json = semantic
            self.pipeline._save(package, run_dir)
            final_path = write_document_resource(package, semantic, run_dir)
            detail = self.run_detail(run_id)
            return {
                "run_id": run_id,
                "status": "complete",
                "message": "业务语义提取完成。",
                "final_resource": str(final_path),
                "semantic_view": detail["semantic_view"],
                "graph": detail["graph"],
            }
        except SemanticExtractionError as exc:
            if exc.partial_result is not None:
                previous = package.semantic_json
                previous_complete = (
                    isinstance(previous, dict)
                    and previous.get("schema_version") == "3.0"
                    and previous.get("completion_status") == "complete"
                )
                if not previous_complete:
                    package.semantic_json = exc.partial_result
                    self.pipeline._save(package, run_dir)
                try:
                    write_document_resource(
                        package,
                        exc.partial_result,
                        run_dir,
                        "document-resource.partial.json",
                    )
                except (OSError, ValueError, TypeError):
                    pass
                detail = self.run_detail(run_id)
                return {
                    "run_id": run_id,
                    "status": "partial",
                    "message": str(exc),
                    "semantic_view": detail["semantic_view"],
                    "graph": detail["graph"],
                }
            return {
                "run_id": run_id,
                "status": "failed",
                "error": str(exc),
            }

    def _set_semantic_status(
        self, run_id: str, semantic_status: str, error: str = ""
    ) -> None:
        with self.lock:
            for job in self.jobs.values():
                for item in job.get("items", []):
                    if item.get("run_id") == run_id:
                        item["semantic_status"] = semantic_status
                        item["semantic_error"] = error
                        return


service = DocumentService()
app = FastAPI(
    title="技术文档解析服务",
    description="技术文档结构解析、历史恢复和业务语义抽取。",
    version="1.0.0",
)


class ModelConfigRequest(BaseModel):
    base_url: str = DEFAULT_API_BASE_URL
    model: str = DEFAULT_MODEL_NAME
    api_key: str = ""


@app.get("/health")
def health() -> dict[str, Any]:
    base_url, model, configured = service.runtime_model_config.settings()
    return {
        "status": "ok",
        "service": "document",
        "model_configured": configured,
        "base_url": base_url,
        "model": model,
    }


@app.get("/api/v1/meta")
def metadata() -> dict[str, Any]:
    base_url, model, configured = service.runtime_model_config.settings()
    return {
        "engines": list(ENGINE_CHOICES),
        "document_types": list(DOCUMENT_TYPES),
        "business_stages": list(BUSINESS_STAGE_CHOICES),
        "model": {
            "base_url": base_url,
            "model": model,
            "configured": configured,
            "masked_key": MASKED_API_KEY if configured else "",
        },
    }


@app.post("/api/v1/jobs", status_code=status.HTTP_202_ACCEPTED)
async def create_job(
    files: Annotated[list[UploadFile], File(description="文档或文件夹")],
    relative_paths: Annotated[list[str] | None, Form()] = None,
    engine: Annotated[str, Form()] = "auto",
    category: Annotated[str, Form()] = "auto",
    business_stage: Annotated[str, Form()] = "unspecified",
    force_reparse: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="请至少上传一个文件。")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=413, detail=f"文件数量不能超过 {MAX_FILES} 个。")
    if category != "auto" and category not in DOCUMENT_TYPES:
        raise HTTPException(status_code=400, detail="文档类型不在允许的枚举中。")
    if engine not in {item["value"] for item in ENGINE_CHOICES}:
        raise HTTPException(status_code=400, detail="解析引擎不受支持。")

    batch_id = uuid.uuid4().hex[:16]
    upload_dir = UPLOAD_ROOT / batch_id
    upload_dir.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, str] = {}
    try:
        for index, upload in enumerate(files):
            original_name = _safe_name(upload.filename or f"document-{index + 1}.bin")
            relative_path = _normalise_relative_path(
                relative_paths[index]
                if relative_paths and index < len(relative_paths)
                else upload.filename,
                original_name,
            )
            uploaded_name = f"__grdir__{batch_id}_{index}_{original_name}"
            target = upload_dir / uploaded_name
            total = 0
            with target.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"单个文件不能超过 100 MB：{original_name}",
                        )
                    handle.write(chunk)
            await upload.close()
            if total == 0:
                raise HTTPException(
                    status_code=400, detail=f"文件内容为空：{original_name}"
                )
            manifest[uploaded_name] = relative_path
        (upload_dir / f"__grdir_manifest__{batch_id}.json").write_text(
            json.dumps({"version": 1, "files": manifest}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        for child in upload_dir.glob("*"):
            child.unlink(missing_ok=True)
        upload_dir.rmdir()
        raise

    job = service.create_job(
        upload_dir,
        engine=engine,
        category=category,
        business_stage=business_stage,
        force_reparse=force_reparse,
        file_count=len(files),
    )
    return job


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    try:
        return service.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/jobs/{job_id}/items/{run_id}")
def get_job_item(job_id: str, run_id: str) -> dict[str, Any]:
    try:
        job = service.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not any(item.get("run_id") == run_id for item in job["items"]):
        raise HTTPException(status_code=404, detail="该任务中没有此文档结果。")
    return _load_run_or_404(run_id)


@app.get("/api/v1/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _load_run_or_404(run_id)


@app.get("/api/v1/history")
def get_history(limit: int = 20) -> dict[str, Any]:
    try:
        records = service.history.list()
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=500, detail=f"历史记录读取失败：{exc}") from exc
    return {"items": records[: max(1, min(limit, 100))], "total": len(records)}


@app.post("/api/v1/history/{run_id}/hide")
def hide_history(run_id: str) -> dict[str, bool]:
    try:
        service.history.hide(run_id)
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"hidden": True}


@app.post("/api/v1/runs/{run_id}/semantics", status_code=status.HTTP_202_ACCEPTED)
def start_semantics(run_id: str) -> dict[str, Any]:
    _load_run_or_404(run_id)
    try:
        return service.start_semantic_task(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/jobs/{job_id}/semantics", status_code=status.HTTP_202_ACCEPTED)
def start_batch_semantics(job_id: str) -> dict[str, Any]:
    try:
        return service.start_batch_semantic_task(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    try:
        return service.get_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/runs/{run_id}/files/{filename}")
def download_run_file(run_id: str, filename: str) -> FileResponse:
    if filename not in DOWNLOAD_FILES:
        raise HTTPException(status_code=404, detail="下载文件不存在。")
    try:
        _, run_dir = service.load_run(run_id)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    target = run_dir / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="下载文件不存在。")
    return FileResponse(target, filename=filename)


@app.get("/api/v1/settings/model")
def get_model_settings() -> dict[str, Any]:
    base_url, model, configured = service.runtime_model_config.settings()
    return {
        "base_url": base_url,
        "model": model,
        "configured": configured,
        "masked_key": MASKED_API_KEY if configured else "",
    }


@app.post("/api/v1/settings/model/test")
def test_model_settings(payload: ModelConfigRequest) -> dict[str, Any]:
    api_key = _candidate_api_key(payload.api_key)
    try:
        message = test_model_connection(payload.base_url, payload.model, api_key)
    except (ValueError, DocumentClassificationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "message": message}


@app.post("/api/v1/settings/model/save")
def save_model_settings(payload: ModelConfigRequest) -> dict[str, Any]:
    api_key = _candidate_api_key(payload.api_key)
    try:
        message = test_model_connection(payload.base_url, payload.model, api_key)
        service.runtime_model_config.save_verified(
            payload.base_url, payload.model, api_key
        )
    except (ValueError, DocumentClassificationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "message": message, "masked_key": MASKED_API_KEY}


def _candidate_api_key(entered_key: str) -> str:
    entered = (entered_key or "").strip()
    if entered in {"", MASKED_API_KEY}:
        existing = service.runtime_model_config.api_key_for_today()
        if not existing:
            raise HTTPException(status_code=400, detail="请填写 API 密钥。")
        return existing
    return entered


def _load_run_or_404(run_id: str) -> dict[str, Any]:
    try:
        return service.run_detail(run_id)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="document-static")
