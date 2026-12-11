"""Export parsed CAX records as a classification-oriented CSV matrix."""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from cax_core.classification import (
    CATEGORY_LABELS,
    DATA_CATEGORIES,
    LAYER_LABELS,
    METADATA_CATEGORIES,
    ensure_classification,
)

STATUS_LABELS = {
    "ok": "完成",
    "failed": "失败",
    "pending": "未处理",
    "processing": "处理中",
}

FIELD_LABELS = {
    "bbox": "包围盒",
    "name": "名称",
    "xmin": "X 最小值",
    "ymin": "Y 最小值",
    "zmin": "Z 最小值",
    "xmax": "X 最大值",
    "ymax": "Y 最大值",
    "zmax": "Z 最大值",
    "volume": "体积",
    "surface_area": "表面积",
    "is_closed": "是否闭合",
    "solids": "实体数",
    "shells": "壳数",
    "faces": "面数",
    "edges": "边数",
    "vertices": "顶点数",
    "face_types": "面类型",
    "features": "设计特征",
    "type": "类型",
    "subtype": "子类型",
    "radius": "半径",
    "confidence": "置信度",
    "face_count": "面数",
    "assembly": "装配",
    "instances": "实例",
    "placement": "位姿",
    "physics": "物理类型",
    "solver": "求解器",
    "models": "仿真模型",
    "phases": "相",
    "time": "时间模型",
    "transient": "是否瞬态",
    "materials": "材料",
    "density": "密度",
    "viscosity": "黏度",
    "boundary_conditions": "边界条件",
    "initial_conditions": "初始条件",
    "constraints": "约束",
    "loads": "载荷",
    "aero": "气动设置",
    "mesh": "网格",
    "nodes": "节点数",
    "cells": "单元数",
    "boundary_faces": "边界面数",
    "interior_faces": "内部面数",
    "cell_types": "单元类型",
    "zones": "分区",
    "quality": "网格质量",
    "field_catalog": "结果场目录",
    "results": "结果场统计",
    "zone_results": "分区结果",
    "field": "结果场",
    "semantic": "语义",
    "location": "位置",
    "phase": "相编号",
    "unit": "单位",
    "coverage": "覆盖率",
    "stats": "统计量",
    "min": "最小值",
    "max": "最大值",
    "mean": "平均值",
    "std": "标准差",
    "derived": "派生指标",
    "rendered_views": "渲染资源",
    "view": "视图",
    "mime_type": "MIME 类型",
    "visual": "视觉语义",
    "summary": "摘要",
    "profile": "视觉画像",
    "primary_class": "主要类别",
    "display_name_zh": "中文名称",
    "aliases_zh": "中文别名",
    "aliases_en": "英文别名",
    "shape_traits": "形状特征",
    "functional_guess": "功能判断",
    "evidence": "判断依据",
    "validation": "质量信息",
    "is_valid": "是否有效",
    "warnings": "警告",
    "errors": "错误",
    "provenance": "处理链路",
    "steps": "处理步骤",
    "source_files": "来源文件",
    "capabilities": "能力声明",
    "geometry": "几何",
    "setup": "设置",
    "render": "渲染",
    "vision": "视觉分析",
}


@dataclass
class MatrixField:
    key: str
    category: str
    title: str
    value: Any


@dataclass
class MatrixRow:
    key: str
    category: str
    title: str
    sort_order: int
    values: dict[str, Any] = field(default_factory=dict)


def _category_order(category: str) -> int:
    if category in DATA_CATEGORIES:
        return DATA_CATEGORIES.index(category)
    if category in METADATA_CATEGORIES:
        return len(DATA_CATEGORIES) + METADATA_CATEGORIES.index(category)
    return 999


def _category_label(layer: str, category: str) -> str:
    layer_label = LAYER_LABELS.get(layer, layer)
    category_label = CATEGORY_LABELS.get(category, category)
    return f"{layer_label} / {category_label}"


def _field_label(key: str) -> str:
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    return key.replace("_", " ").strip() or "值"


def _item_label(item: Any, index: int) -> str:
    if not isinstance(item, dict):
        return str(index)
    parts: list[str] = []
    for key in ("field", "name", "material", "zone", "view", "id", "type"):
        value = item.get(key)
        if value is not None and value != "":
            parts.append(str(value))
    if item.get("location"):
        parts.append(str(item["location"]))
    phase = item.get("phase")
    if phase is not None and phase != "":
        parts.append(f"phase-{phase}")
    label = "-".join(parts) if parts else str(index)
    label = re.sub(r"\s+", " ", label).strip()
    return label[:80] or str(index)


def _safe_key(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "_", value).strip("_") or "value"


def _with_unit(title: str, unit: Optional[str]) -> str:
    return f"{title}（{unit}）" if unit else title


def _facet_title(facet: dict[str, Any]) -> str:
    key = str(facet.get("key") or "")
    match = re.match(r"cad\.part\.(\d+)\.(.+)$", key)
    if match:
        part_number = int(match.group(1)) + 1
        field_name = match.group(2).split(".")[-1]
        return f"部件 {part_number} · {_field_label(field_name)}"
    return str(facet.get("label_zh") or facet.get("key") or "值")


def _bbox_fields(facet: dict[str, Any], value: dict[str, Any]) -> list[MatrixField]:
    try:
        dimensions = (
            ("x", float(value["xmax"]) - float(value["xmin"])),
            ("y", float(value["ymax"]) - float(value["ymin"])),
            ("z", float(value["zmax"]) - float(value["zmin"])),
        )
    except (KeyError, TypeError, ValueError):
        return []
    return [
        MatrixField(
            key=f"{facet['key']}.{axis}_size",
            category=facet["category"],
            title=_with_unit(f"{_facet_title(facet)} · {axis.upper()} 向尺寸", facet.get("unit")),
            value=size,
        )
        for axis, size in dimensions
    ]


def _flatten_value(
    value: Any,
    facet: dict[str, Any],
    *,
    key_path: str,
    title_path: str,
) -> list[MatrixField]:
    if value is None:
        return [MatrixField(key_path, facet["category"], title_path, None)]
    if isinstance(value, dict):
        if (facet.get("json_pointer") or "").endswith("/bbox"):
            fields = _bbox_fields(facet, value)
            if fields:
                return fields
        fields: list[MatrixField] = []
        for child_key, child_value in value.items():
            child_label = _field_label(str(child_key))
            fields.extend(
                _flatten_value(
                    child_value,
                    facet,
                    key_path=f"{key_path}.{_safe_key(str(child_key))}",
                    title_path=f"{title_path} · {child_label}",
                )
            )
        return fields or [MatrixField(key_path, facet["category"], title_path, None)]
    if isinstance(value, list):
        if not value:
            return [MatrixField(key_path, facet["category"], title_path, None)]
        if all(not isinstance(item, (dict, list)) for item in value):
            return [
                MatrixField(
                    key_path,
                    facet["category"],
                    _with_unit(title_path, facet.get("unit")),
                    " | ".join(str(item) for item in value),
                )
            ]
        fields: list[MatrixField] = []
        for index, item in enumerate(value, start=1):
            item_label = _item_label(item, index)
            fields.extend(
                _flatten_value(
                    item,
                    facet,
                    key_path=f"{key_path}[{_safe_key(item_label)}]",
                    title_path=f"{title_path}[{item_label}]",
                )
            )
        return fields
    return [
        MatrixField(
            key=key_path,
            category=facet["category"],
            title=_with_unit(title_path, facet.get("unit")),
            value=value,
        )
    ]


def _facet_fields(facet: dict[str, Any], value: Any) -> list[MatrixField]:
    return _flatten_value(
        value,
        facet,
        key_path=f"{facet['layer']}.{facet['key']}",
        title_path=_facet_title(facet),
    )


def _resolve_pointer(document: dict[str, Any], pointer: str) -> tuple[bool, Any]:
    current: Any = document
    if not pointer.startswith("/"):
        return False, None
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if token not in current:
                return False, None
            current = current[token]
        elif isinstance(current, list):
            try:
                current = current[int(token)]
            except (ValueError, IndexError):
                return False, None
        else:
            return False, None
    return True, current


def _unique_headers(records: Iterable[dict[str, Any]]) -> list[tuple[str, str]]:
    base_counts: dict[str, int] = {}
    selected = list(records)
    for record in selected:
        base = str(record.get("title") or record.get("relative_path") or record["id"])
        base_counts[base] = base_counts.get(base, 0) + 1

    used: set[str] = set()
    result: list[tuple[str, str]] = []
    for record in selected:
        record_id = str(record["id"])
        base = str(record.get("title") or record.get("relative_path") or record_id)
        header = base
        if base_counts[base] > 1:
            header = f"{base} [{record_id[:6]}]"
        candidate = header
        counter = 2
        while candidate in used:
            candidate = f"{header} ({counter})"
            counter += 1
        used.add(candidate)
        result.append((record_id, candidate))
    return result


def build_matrix(
    records: list[dict[str, Any]],
    docs: dict[str, dict[str, Any]],
    *,
    only_ok: bool = False,
    layer: Optional[str] = None,
    category: Optional[str] = None,
) -> tuple[list[tuple[str, str]], list[MatrixRow]]:
    selected = [
        record for record in records
        if not only_ok or record.get("status") == "ok"
    ]
    columns = _unique_headers(selected)
    rows: dict[str, MatrixRow] = {}

    def add_field(record_id: str, field: MatrixField) -> None:
        if field.category not in CATEGORY_LABELS:
            return
        field_layer = (
            "data" if field.category in DATA_CATEGORIES else "metadata"
        )
        if layer and field_layer != layer:
            return
        if category and field.category != category:
            return
        row = rows.setdefault(
            field.key,
            MatrixRow(
                key=field.key,
                category=_category_label(field_layer, field.category),
                title=field.title,
                sort_order=_category_order(field.category),
            ),
        )
        row.values[record_id] = field.value

    for record in selected:
        record_id = str(record["id"])
        add_field(
            record_id,
            MatrixField(
                key="metadata.record.status",
                category="quality",
                title="处理状态",
                value=STATUS_LABELS.get(
                    str(record.get("status") or ""),
                    record.get("status"),
                ),
            ),
        )
        if record.get("error"):
            add_field(
                record_id,
                MatrixField(
                    key="metadata.record.error",
                    category="quality",
                    title="处理错误",
                    value=record["error"],
                ),
            )

        document = docs.get(record_id) or {}
        if not document:
            continue
        classification = (
            (document.get("meta") or {}).get("classification")
            or record.get("classification")
            or ensure_classification(document)
        )
        for facet in classification.get("facets") or []:
            exists, value = _resolve_pointer(document, facet.get("json_pointer") or "")
            if not exists:
                continue
            for field_item in _facet_fields(facet, value):
                add_field(record_id, field_item)

    ordered = sorted(
        rows.values(),
        key=lambda row: (
            row.sort_order,
            row.category,
            row.title,
        ),
    )
    return columns, ordered


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return ""
        return value
    text = str(value)
    if text.startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    return str(value)


def build_matrix_payload(
    records: list[dict[str, Any]],
    docs: dict[str, dict[str, Any]],
    *,
    only_ok: bool = False,
    layer: Optional[str] = None,
    category: Optional[str] = None,
    offset: int = 0,
    limit: int = 300,
) -> dict[str, Any]:
    columns, rows = build_matrix(
        records,
        docs,
        only_ok=only_ok,
        layer=layer,
        category=category,
    )
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(int(limit), 5000))
    page = rows[safe_offset:safe_offset + safe_limit]
    return {
        "columns": [
            {"record_id": record_id, "title": title}
            for record_id, title in columns
        ],
        "headers": ["分类", "标题", *(title for _record_id, title in columns)],
        "rows": [
            {
                "key": row.key,
                "category": row.category,
                "title": row.title,
                "values": [
                    _json_value(row.values.get(record_id))
                    for record_id, _title in columns
                ],
            }
            for row in page
        ],
        "total_rows": len(rows),
        "total_records": len(columns),
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": safe_offset + safe_limit < len(rows),
    }


def build_matrix_csv(
    records: list[dict[str, Any]],
    docs: dict[str, dict[str, Any]],
    *,
    only_ok: bool = False,
    layer: Optional[str] = None,
    category: Optional[str] = None,
) -> bytes:
    columns, rows = build_matrix(
        records,
        docs,
        only_ok=only_ok,
        layer=layer,
        category=category,
    )
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["分类", "标题", *(header for _record_id, header in columns)])
    for row in rows:
        writer.writerow([
            row.category,
            row.title,
            *(_csv_value(row.values.get(record_id)) for record_id, _header in columns),
        ])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
