from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = BASE_DIR / "static"


def _service_url(env_name: str, default: str) -> str:
    return os.getenv(env_name, default).rstrip("/")


def _module_api(module: dict[str, Any], path: str) -> str:
    return module["url"] + path


class ModelProfileRequest(BaseModel):
    base_url: str = Field(default="https://api.deepseek.com", min_length=1)
    model: str = Field(default="deepseek-flash", min_length=1)
    api_key: str | None = None


async def _get_json(
    client: httpx.AsyncClient, url: str
) -> dict[str, Any] | list[Any] | None:
    try:
        response = await client.get(url)
        response.raise_for_status()
        return response.json()
    except Exception:
        return None


def _normalise_time(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return text
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.isoformat()


def _module_tasks(
    module: dict[str, Any], payload: Any
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    if module["id"] == "cax":
        for item in (payload or {}).get("items", []) if isinstance(payload, dict) else []:
            total = int(item.get("total") or 0)
            done = int(item.get("done") or 0)
            tasks.append(
                {
                    "id": item["id"],
                    "module": module["id"],
                    "module_name": module["name"],
                    "short_name": module["short_name"],
                    "title": f"CAD/CAE 解析任务 · {done}/{total}",
                    "summary": f"成功 {done} 个，失败 {item.get('failed') or 0} 个",
                    "status": item.get("status") or "unknown",
                    "created_at": _normalise_time(item.get("created_at")),
                    "route": f"/cax?run_id={item['id']}",
                }
            )
    elif module["id"] == "document":
        for item in (payload or {}).get("items", []) if isinstance(payload, dict) else []:
            tasks.append(
                {
                    "id": item["id"],
                    "module": module["id"],
                    "module_name": module["name"],
                    "short_name": module["short_name"],
                    "title": item.get("filename") or "未命名文档",
                    "summary": item.get("status") or "已完成解析",
                    "status": "completed",
                    "created_at": _normalise_time(item.get("time")),
                    "route": f"/document?run_id={item['id']}",
                }
            )
    elif module["id"] == "timeseries":
        for item in payload if isinstance(payload, list) else []:
            report_count = int(item.get("report_count") or 0)
            input_count = int(item.get("input_file_count") or 0)
            tasks.append(
                {
                    "id": item["run_id"],
                    "module": module["id"],
                    "module_name": module["name"],
                    "short_name": module["short_name"],
                    "title": item.get("label") or "时序数据任务",
                    "summary": f"输入 {input_count} 个，生成 {report_count} 个解析结果",
                    "status": str(item.get("status") or "unknown").lower(),
                    "created_at": _normalise_time(item.get("created_at")),
                    "route": f"/timeseries?run_id={item['run_id']}",
                }
            )
    return tasks


MODULES = (
    {
        "id": "cax",
        "name": "CAD/CAE 模型解析",
        "short_name": "CAX",
        "description": "提取几何、网格、材料、结果场及质量信息，支持分类检索、性能查看和结果导出。",
        "url": _service_url("CAX_SERVICE_URL", "http://127.0.0.1:8101"),
        "health_url": _service_url("CAX_SERVICE_URL", "http://127.0.0.1:8101")
        + "/api/health",
    },
    {
        "id": "document",
        "name": "技术文档解析",
        "short_name": "DOC",
        "description": "对技术文档执行结构解析、文档分类、业务语义抽取、证据定位和结果导出。",
        "url": _service_url("DOCUMENT_SERVICE_URL", "http://127.0.0.1:8102"),
        "health_url": _service_url("DOCUMENT_SERVICE_URL", "http://127.0.0.1:8102")
        + "/health",
    },
    {
        "id": "timeseries",
        "name": "时序数据解析",
        "short_name": "TS",
        "description": "对时序文件和数据库表执行字段识别、统计分析、语义标注、趋势查看和结果导出。",
        "url": _service_url("TIMESERIES_SERVICE_URL", "http://127.0.0.1:8103"),
        "health_url": _service_url("TIMESERIES_SERVICE_URL", "http://127.0.0.1:8103")
        + "/health",
    },
)


app = FastAPI(title="商用飞机数据解析系统", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="portal-static")


@app.middleware("http")
async def disable_frontend_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


@app.get("/api/portal/config")
def portal_config() -> dict[str, Any]:
    return {"modules": MODULES}


@app.get("/api/portal/health")
async def portal_health() -> dict[str, Any]:
    results = []
    timeout = httpx.Timeout(1.5)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for module in MODULES:
            state = "offline"
            detail = ""
            try:
                response = await client.get(module["health_url"])
                response.raise_for_status()
                state = "online"
            except Exception as exc:
                detail = type(exc).__name__
            results.append(
                {
                    "id": module["id"],
                    "name": module["name"],
                    "status": state,
                    "detail": detail,
                }
            )
    return {
        "status": "ok",
        "modules": results,
        "online_count": sum(item["status"] == "online" for item in results),
    }


@app.get("/api/portal/overview")
async def portal_overview(
    limit: int = Query(default=6, ge=1, le=20),
) -> dict[str, Any]:
    timeout = httpx.Timeout(4.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async def collect(module: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            if module["id"] == "cax":
                settings_url = _module_api(module, "/api/config")
                history_url = _module_api(module, f"/api/runs?limit={limit}")
            elif module["id"] == "document":
                settings_url = _module_api(module, "/api/v1/settings/model")
                history_url = _module_api(
                    module, f"/api/v1/history?limit={limit}"
                )
            else:
                settings_url = _module_api(module, "/api/v1/settings/model")
                history_url = _module_api(
                    module, f"/api/v1/agent/runs?limit={limit}"
                )
            health, settings, history = await asyncio.gather(
                _get_json(client, module["health_url"]),
                _get_json(client, settings_url),
                _get_json(client, history_url),
            )
            online = bool(health)
            if module["id"] == "cax":
                model_configured = bool(
                    (settings or {}).get("server_key_configured")
                ) if isinstance(settings, dict) else False
                model = (
                    (settings or {}).get("model")
                    if isinstance(settings, dict)
                    else None
                )
            else:
                model_configured = bool(
                    (settings or {}).get("configured")
                ) if isinstance(settings, dict) else False
                model = (
                    (settings or {}).get("model")
                    if isinstance(settings, dict)
                    else None
                )
            module_tasks = _module_tasks(module, history)
            module_summary = {
                "id": module["id"],
                "name": module["name"],
                "short_name": module["short_name"],
                "status": "online" if online else "offline",
                "model_configured": model_configured,
                "model": model,
                "task_count": len(module_tasks),
                "latest_task_at": (
                    module_tasks[0]["created_at"] if module_tasks else None
                ),
            }
            return module_summary, module_tasks

        collected = await asyncio.gather(*(collect(module) for module in MODULES))

    modules = [item[0] for item in collected]
    tasks = [task for item in collected for task in item[1]]
    tasks.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return {
        "status": "ok",
        "online_count": sum(item["status"] == "online" for item in modules),
        "modules": modules,
        "tasks": tasks[:limit],
        "task_count": len(tasks),
    }


@app.get("/api/portal/model-settings")
async def portal_model_settings() -> dict[str, Any]:
    timeout = httpx.Timeout(4.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async def collect(module: dict[str, Any]) -> dict[str, Any]:
            url = (
                _module_api(module, "/api/config")
                if module["id"] == "cax"
                else _module_api(module, "/api/v1/settings/model")
            )
            payload = await _get_json(client, url)
            data = payload if isinstance(payload, dict) else {}
            if module["id"] == "cax":
                configured = bool(data.get("server_key_configured"))
            else:
                configured = bool(data.get("configured"))
            return {
                "id": module["id"],
                "name": module["name"],
                "short_name": module["short_name"],
                "configured": configured,
                "base_url": data.get("base_url") or "",
                "model": data.get("model") or "",
                "key_masked": "********" if configured else "",
            }

        modules = await asyncio.gather(*(collect(module) for module in MODULES))
    return {
        "status": "ok",
        "modules": modules,
        "configured_count": sum(item["configured"] for item in modules),
    }


@app.post("/api/portal/model-settings/test")
async def test_portal_model_settings(
    payload: ModelProfileRequest,
) -> dict[str, Any]:
    timeout = httpx.Timeout(60.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async def test_one(module: dict[str, Any]) -> dict[str, Any]:
            try:
                if module["id"] == "cax":
                    headers = {"x_api_key": payload.api_key} if payload.api_key else {}
                    response = await client.post(
                        _module_api(module, "/api/config/test"),
                        json={
                            "base_url": payload.base_url,
                            "model": payload.model,
                            "timeout": 120,
                        },
                        headers=headers,
                    )
                else:
                    response = await client.post(
                        _module_api(module, "/api/v1/settings/model/test"),
                        json={
                            "base_url": payload.base_url,
                            "model": payload.model,
                            "api_key": payload.api_key or "",
                        },
                    )
                body = response.json()
                return {
                    "id": module["id"],
                    "name": module["name"],
                    "success": response.is_success,
                    "message": body.get("message")
                    or body.get("detail")
                    or ("连接成功" if response.is_success else "连接失败"),
                }
            except Exception as exc:
                return {
                    "id": module["id"],
                    "name": module["name"],
                    "success": False,
                    "message": f"{type(exc).__name__}: {exc}",
                }

        results = await asyncio.gather(*(test_one(module) for module in MODULES))
    return {
        "status": "ok" if all(item["success"] for item in results) else "partial",
        "results": results,
    }


@app.post("/api/portal/model-settings/save")
async def save_portal_model_settings(
    payload: ModelProfileRequest,
) -> dict[str, Any]:
    internal_token = os.getenv("PORTAL_INTERNAL_TOKEN", "")
    if not internal_token:
        raise HTTPException(
            status_code=503,
            detail="统一配置同步不可用：请通过 start.ps1 启动系统。",
        )
    timeout = httpx.Timeout(60.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async def save_one(module: dict[str, Any]) -> dict[str, Any]:
            try:
                if module["id"] == "cax":
                    response = await client.post(
                        _module_api(module, "/api/internal/config"),
                        json={
                            "base_url": payload.base_url,
                            "model": payload.model,
                            "timeout": 120,
                            "api_key": payload.api_key,
                        },
                        headers={"x-portal-token": internal_token},
                    )
                else:
                    response = await client.post(
                        _module_api(module, "/api/v1/settings/model/save"),
                        json={
                            "base_url": payload.base_url,
                            "model": payload.model,
                            "api_key": payload.api_key or "",
                        },
                    )
                body = response.json()
                return {
                    "id": module["id"],
                    "name": module["name"],
                    "success": response.is_success,
                    "message": body.get("message")
                    or body.get("detail")
                    or ("已保存" if response.is_success else "保存失败"),
                }
            except Exception as exc:
                return {
                    "id": module["id"],
                    "name": module["name"],
                    "success": False,
                    "message": f"{type(exc).__name__}: {exc}",
                }

        results = await asyncio.gather(*(save_one(module) for module in MODULES))
    return {
        "status": "ok" if all(item["success"] for item in results) else "partial",
        "results": results,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
@app.get("/cax", include_in_schema=False)
@app.get("/document", include_in_schema=False)
@app.get("/timeseries", include_in_schema=False)
@app.get("/tasks", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
