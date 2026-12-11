"""Build the deliverable, content-centred key-data enrichment JSON."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import ValidationError, validate

from document_and_text_data_resource_construction_system.semantic_taxonomy import scenario_for_document_type


DOCUMENT_TYPE_CODES = {
    "需求规范": "REQUIREMENT_SPECIFICATION",
    "接口控制文件": "INTERFACE_CONTROL_DOCUMENT",
    "设计说明": "DESIGN_DESCRIPTION",
    "符合性报告": "COMPLIANCE_REPORT",
    "计算分析报告": "CALCULATION_ANALYSIS_REPORT",
    "工艺规程": "PROCESS_SPECIFICATION",
    "作业指导书": "WORK_INSTRUCTION",
    "检验规程": "INSPECTION_SPECIFICATION",
    "检验记录": "INSPECTION_RECORD",
    "不合格品报告": "NONCONFORMING_PRODUCT_REPORT",
    "试验大纲": "TEST_OUTLINE",
    "试验任务书": "TEST_TASK_ORDER",
    "测试记录": "TEST_RECORD",
    "试验报告": "TEST_REPORT",
    "试飞报告": "FLIGHT_TEST_REPORT",
    "飞行手册": "FLIGHT_MANUAL",
    "运行手册": "OPERATION_MANUAL",
    "维修手册": "MAINTENANCE_MANUAL",
    "零部件目录": "PARTS_CATALOG",
    "线路图": "WIRING_DIAGRAM",
    "服务通告": "SERVICE_BULLETIN",
    "质量问题单": "QUALITY_ISSUE_FORM",
    "故障报告": "FAILURE_REPORT",
    "评审纪要": "REVIEW_MINUTES",
    "适航指令": "AIRWORTHINESS_DIRECTIVE",
    "规章标准": "REGULATION_STANDARD",
}

_FACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "fact_id", "field_code", "field_name", "category", "original_value",
        "normalized_value", "value_type", "unit", "confidence", "record_id",
    ],
    "properties": {
        "fact_id": {"type": "string", "minLength": 1},
        "field_code": {"type": "string", "minLength": 1},
        "field_name": {"type": "string", "minLength": 1},
        "category": {"type": "string", "minLength": 1},
        "original_value": {"type": ["string", "number", "boolean"]},
        "normalized_value": {"type": ["string", "number", "boolean", "null"]},
        "value_type": {"enum": ["string", "number", "boolean", "date", "datetime"]},
        "unit": {"type": ["string", "null"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "record_id": {"type": ["string", "null"]},
    },
}

_KEYWORD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["original_term", "normalized_term", "term_type"],
    "properties": {
        "original_term": {"type": "string", "minLength": 1},
        "normalized_term": {"type": "string", "minLength": 1},
        "term_type": {"type": "string", "minLength": 1},
    },
}

_RECORD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["record_id", "record_type", "record_name", "attributes", "confidence"],
    "properties": {
        "record_id": {"type": "string", "minLength": 1},
        "record_type": {"type": "string", "minLength": 1},
        "record_name": {"type": "string", "minLength": 1},
        "attributes": {"type": "array", "items": _FACT_SCHEMA},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}

FINAL_RESOURCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version", "resource_id", "resource_type", "identity",
        "classification", "business_context", "source", "content_reference",
        "document_enrichment", "quality", "processing", "extensions",
    ],
    "properties": {
        "schema_version": {"const": "1.0"},
        "resource_id": {"type": "string", "minLength": 1},
        "resource_type": {"const": "document"},
        "identity": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "document_number", "version", "status", "language"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "document_number": {"type": ["string", "number", "null"]},
                "version": {"type": ["string", "number", "null"]},
                "status": {"type": ["string", "number", "boolean", "null"]},
                "language": {"type": "string", "minLength": 1},
            },
        },
        "classification": {
            "type": "object", "additionalProperties": False,
            "required": [
                "document_type", "document_type_code", "business_scenario",
                "confidence", "basis",
            ],
            "properties": {
                "document_type": {"type": "string", "minLength": 1},
                "document_type_code": {"type": "string", "minLength": 1},
                "business_scenario": {"type": "string", "minLength": 1},
                "confidence": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
                "basis": {"type": ["string", "null"]},
            },
        },
        "business_context": {
            "type": "object", "additionalProperties": False,
            "required": [
                "domain", "business_stage", "aircraft_models", "ata_chapters",
                "systems", "organizations", "tags",
            ],
            "properties": {
                "domain": {"type": ["string", "null"]},
                "business_stage": {"type": ["string", "null"]},
                "aircraft_models": {"type": "array", "items": {"type": "string"}},
                "ata_chapters": {"type": "array", "items": {"type": "string"}},
                "systems": {"type": "array", "items": {"type": "string"}},
                "organizations": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
        },
        "source": {
            "type": "object", "additionalProperties": False,
            "required": [
                "filename", "file_format", "media_type", "size_bytes", "sha256",
                "source_system", "original_metadata",
            ],
            "properties": {
                "filename": {"type": "string", "minLength": 1},
                "file_format": {"type": "string"},
                "media_type": {"type": "string", "minLength": 1},
                "size_bytes": {"type": "integer", "minimum": 0},
                "sha256": {"type": "string", "minLength": 1},
                "source_system": {"type": ["string", "null"]},
                "original_metadata": {
                    "type": "object", "additionalProperties": False,
                    "required": ["author", "created_at", "modified_at"],
                    "properties": {
                        "author": {"type": ["string", "null"]},
                        "created_at": {"type": ["string", "null"]},
                        "modified_at": {"type": ["string", "null"]},
                    },
                },
            },
        },
        "content_reference": {
            "type": "object", "additionalProperties": False,
            "required": [
                "format", "path", "encoding", "sha256", "assets_path", "statistics",
            ],
            "properties": {
                "format": {"const": "markdown"},
                "path": {"type": "string", "minLength": 1},
                "encoding": {"const": "utf-8"},
                "sha256": {"type": "string", "minLength": 1},
                "assets_path": {"type": ["string", "null"]},
                "statistics": {
                    "type": "object", "additionalProperties": False,
                    "required": ["section_count", "table_count", "image_count"],
                    "properties": {
                        "section_count": {"type": "integer", "minimum": 0},
                        "table_count": {"type": "integer", "minimum": 0},
                        "image_count": {"type": "integer", "minimum": 0},
                    },
                },
            },
        },
        "document_enrichment": {
            "type": "object",
            "additionalProperties": False,
            "required": ["summary", "key_topics", "enriched_contents"],
            "properties": {
                "summary": {"type": ["string", "null"]},
                "key_topics": {"type": "array", "items": {"type": "string"}},
                "enriched_contents": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": [
                            "content_id", "content_type", "heading",
                            "original_content", "semantic_enrichment",
                        ],
                        "properties": {
                            "content_id": {"type": "string", "minLength": 1},
                            "content_type": {"type": "string", "minLength": 1},
                            "heading": {"type": ["string", "null"]},
                            "original_content": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["format", "text", "markdown_anchor"],
                                "properties": {
                                    "format": {"enum": ["text", "table", "title", "list", "image"]},
                                    "text": {"type": "string", "minLength": 1},
                                    "markdown_anchor": {"type": ["string", "null"]},
                                },
                            },
                            "semantic_enrichment": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": [
                                    "summary", "business_meaning", "key_facts",
                                    "keywords", "records", "review_status",
                                ],
                                "properties": {
                                    "summary": {"type": ["string", "null"]},
                                    "business_meaning": {"type": ["string", "null"]},
                                    "key_facts": {"type": "array", "items": _FACT_SCHEMA},
                                    "keywords": {"type": "array", "items": _KEYWORD_SCHEMA},
                                    "records": {"type": "array", "items": _RECORD_SCHEMA},
                                    "review_status": {"type": "string", "minLength": 1},
                                },
                            },
                        },
                    },
                },
            },
        },
        "quality": {
            "type": "object", "additionalProperties": False,
            "required": ["score", "review_status", "issues", "warnings"],
            "properties": {
                "score": {"type": ["number", "null"]},
                "review_status": {"type": "string", "minLength": 1},
                "issues": {
                    "type": "array",
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["issue_code", "severity", "message", "target_id"],
                        "properties": {
                            "issue_code": {"type": "string", "minLength": 1},
                            "severity": {"type": "string", "minLength": 1},
                            "message": {"type": "string", "minLength": 1},
                            "target_id": {"type": ["string", "null"]},
                        },
                    },
                },
                "warnings": {"type": "array", "items": {"type": "string"}},
            },
        },
        "processing": {
            "type": "object", "additionalProperties": False,
            "required": ["status", "parser", "enrichment", "completed_at"],
            "properties": {
                "status": {"enum": ["completed", "partial"]},
                "parser": {
                    "type": "object", "additionalProperties": False,
                    "required": ["name", "version"],
                    "properties": {
                        "name": {"type": "string"},
                        "version": {"type": "string"},
                    },
                },
                "enrichment": {
                    "type": "object", "additionalProperties": False,
                    "required": ["method", "model", "completion_status"],
                    "properties": {
                        "method": {"type": "string", "minLength": 1},
                        "model": {"type": ["string", "null"]},
                        "completion_status": {"enum": ["complete", "partial"]},
                    },
                },
                "completed_at": {"type": "string", "minLength": 1},
            },
        },
        "extensions": {"type": "object"},
    },
}


_NUMBER_WITH_UNIT = re.compile(
    r"^\s*(?:约|大约)?\s*(-?\d+(?:\.\d+)?)\s*"
    r"(℃|°C|毫米|厘米|米|千米|克|千克|秒|分钟|小时|mm|cm|km|kg|ft|NM|Hz|kHz|MHz|%|V|A)\s*$",
    re.IGNORECASE,
)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEYWORD_NAMES = ("机型", "系统", "部件", "设备", "件号", "标准", "组织", "单位", "故障", "材料")


def _unique(values):
    return list(dict.fromkeys(value for value in values if value not in (None, "")))


def _normalise_value(value):
    if isinstance(value, bool):
        return value, "boolean", None
    if isinstance(value, (int, float)):
        return value, "number", None
    text = str(value).strip()
    if _DATE.fullmatch(text):
        return text, "date", None
    match = _NUMBER_WITH_UNIT.fullmatch(text)
    if match:
        number = float(match.group(1))
        if number.is_integer():
            number = int(number)
        return number, "number", match.group(2)
    return text, "string", None


def _anchor(heading):
    if not heading:
        return None
    anchor = re.sub(r"[^\w\u4e00-\u9fff -]", "", str(heading).strip().lower())
    return re.sub(r"\s+", "-", anchor).strip("-") or None


def _semantic_facts(semantic):
    facts = []
    for node in semantic.get("nodes", []):
        for index, item in enumerate(node.get("values", []), 1):
            value = item.get("value")
            normalised, value_type, unit = _normalise_value(value)
            facts.append({
                "fact_id": f"fact-{hashlib.sha256((node.get('node_id', '') + '|' + str(index) + '|' + str(value)).encode('utf-8')).hexdigest()[:12]}",
                "field_code": node.get("node_id") or node.get("name") or "unknown",
                "field_name": node.get("name") or node.get("node_id") or "未知字段",
                "category": node.get("category") or "其他",
                "original_value": value,
                "normalized_value": normalised,
                "value_type": value_type,
                "unit": unit,
                "confidence": float(item.get("confidence", 0)),
                "record_id": item.get("record_id"),
                "evidence_block_ids": list(item.get("evidence_block_ids", [])),
            })
    return facts


def _public_fact(fact):
    return {key: value for key, value in fact.items() if key not in {"evidence_block_ids"}}


def _first_fact_value(facts, names):
    for fact in facts:
        if fact["field_name"] in names:
            return fact["original_value"]
    return None


def _values_matching(facts, token):
    return _unique(str(fact["normalized_value"]) for fact in facts if token in fact["field_name"])


def _block_heading(block):
    section_path = block.attributes.get("section_path", []) if block.attributes else []
    if section_path:
        return str(section_path[-1])
    if block.block_type == "title":
        return block.text.strip()
    return None


def _content_format(block_type):
    if block_type in {"table", "title", "list", "image"}:
        return block_type
    return "text"


def _records_for_facts(facts):
    grouped: dict[str, list[dict]] = {}
    for fact in facts:
        if fact.get("record_id"):
            grouped.setdefault(str(fact["record_id"]), []).append(fact)
    records = []
    for record_id, items in grouped.items():
        categories = _unique(item["category"] for item in items)
        records.append({
            "record_id": record_id,
            "record_type": categories[0] if len(categories) == 1 else "混合业务记录",
            "record_name": "、".join(categories),
            "attributes": [_public_fact(item) for item in items],
            "confidence": min(item["confidence"] for item in items),
        })
    return records


def _enriched_contents(package, facts):
    by_block: dict[str, list[dict]] = {}
    for fact in facts:
        for block_id in fact["evidence_block_ids"]:
            by_block.setdefault(block_id, []).append(fact)
    contents = []
    block_to_content = {}
    for block in package.blocks:
        block_facts = by_block.get(block.block_id, [])
        if not block_facts or not block.text.strip():
            continue
        categories = _unique(fact["category"] for fact in block_facts)
        field_names = _unique(fact["field_name"] for fact in block_facts)
        heading = _block_heading(block)
        keywords = []
        seen_keywords = set()
        for fact in block_facts:
            value = fact["original_value"]
            if any(token in fact["field_name"] for token in _KEYWORD_NAMES) and isinstance(value, (str, int, float)):
                key = (str(value), fact["field_code"])
                if key not in seen_keywords:
                    keywords.append({
                        "original_term": str(value),
                        "normalized_term": str(fact["normalized_value"]),
                        "term_type": fact["field_code"],
                    })
                    seen_keywords.add(key)
        content_id = f"content-{len(contents) + 1:03d}"
        contents.append({
            "content_id": content_id,
            "content_type": block.block_type or "text",
            "heading": heading,
            "original_content": {
                "format": _content_format(block.block_type),
                "text": block.text,
                "markdown_anchor": _anchor(heading),
            },
            "semantic_enrichment": {
                "summary": f"该原文提取出{len(block_facts)}项关键业务数据：{'、'.join(field_names)}。",
                "business_meaning": f"该原文为{'、'.join(categories)}提供关键数据依据。",
                "key_facts": [_public_fact(fact) for fact in block_facts],
                "keywords": keywords,
                "records": _records_for_facts(block_facts),
                "review_status": "pending_review",
            },
        })
        block_to_content[block.block_id] = content_id
    return contents, block_to_content


def build_document_resource(package, semantic, markdown_filename="document.md"):
    """Return the fixed deliverable schema; graph and layout data stay internal."""
    facts = _semantic_facts(semantic)
    category = package.metadata.document_category
    scenario = scenario_for_document_type(category)
    classification = package.processing_info.get("classification", {})
    title_block = next((block for block in package.blocks if block.block_type == "title" and block.text.strip()), None)
    title = title_block.text.strip() if title_block else Path(package.metadata.filename).stem
    summaries = _unique(str(value).strip() for value in semantic.get("summaries", []) if value)
    topics = _unique(fact["category"] for fact in facts)
    markdown_hash = hashlib.sha256(package.markdown.encode("utf-8")).hexdigest()
    enriched_contents, block_to_content = _enriched_contents(package, facts)
    issues = []
    for issue in package.quality_issues:
        issues.append({
            "issue_code": issue.issue_code,
            "severity": issue.severity,
            "message": issue.message,
            "target_id": block_to_content.get(issue.block_id),
        })
    result = {
        "schema_version": "1.0",
        "resource_id": package.metadata.document_id,
        "resource_type": "document",
        "identity": {
            "title": title,
            "document_number": _first_fact_value(facts, {"文档编号"}),
            "version": _first_fact_value(facts, {"版本/修订号"}),
            "status": _first_fact_value(facts, {"文件状态", "文档状态"}),
            "language": "zh-CN",
        },
        "classification": {
            "document_type": category,
            "document_type_code": DOCUMENT_TYPE_CODES.get(category, category),
            "business_scenario": scenario,
            "confidence": classification.get("confidence"),
            "basis": classification.get("reason"),
        },
        "business_context": {
            "domain": "商用飞机",
            "business_stage": package.metadata.business_stage,
            "aircraft_models": _values_matching(facts, "机型"),
            "ata_chapters": _values_matching(facts, "ATA章节"),
            "systems": _values_matching(facts, "系统"),
            "organizations": _unique(
                _values_matching(facts, "单位") + _values_matching(facts, "机构")
            ),
            "tags": _unique([category, scenario] + topics),
        },
        "source": {
            "filename": package.metadata.filename,
            "file_format": Path(package.metadata.filename).suffix.lower().lstrip("."),
            "media_type": package.metadata.media_type,
            "size_bytes": package.metadata.size_bytes,
            "sha256": package.metadata.sha256,
            "source_system": package.metadata.source_system,
            "original_metadata": {"author": None, "created_at": None, "modified_at": None},
        },
        "content_reference": {
            "format": "markdown",
            "path": markdown_filename,
            "encoding": "utf-8",
            "sha256": markdown_hash,
            "assets_path": "visuals/" if package.visual_paths else None,
            "statistics": {
                "section_count": sum(block.block_type == "title" for block in package.blocks),
                "table_count": sum(block.block_type == "table" for block in package.blocks),
                "image_count": sum(block.block_type == "image" for block in package.blocks),
            },
        },
        "document_enrichment": {
            "summary": "\n".join(summaries) if summaries else None,
            "key_topics": topics,
            "enriched_contents": enriched_contents,
        },
        "quality": {
            "score": package.quality_score,
            "review_status": package.review_status,
            "issues": issues,
            "warnings": list(package.processing_warnings),
        },
        "processing": {
            "status": "completed" if semantic.get("completion_status") == "complete" else "partial",
            "parser": {"name": package.metadata.parser_name, "version": package.metadata.parser_version},
            "enrichment": {
                "method": "rules_and_llm",
                "model": semantic.get("model"),
                "completion_status": semantic.get("completion_status", "complete"),
            },
            "completed_at": datetime.now(timezone.utc).isoformat(),
        },
        "extensions": {},
    }
    try:
        validate(result, FINAL_RESOURCE_SCHEMA)
    except ValidationError as exc:
        location = ".".join(str(part) for part in exc.path) or "root"
        raise ValueError(f"最终关键数据增强 JSON 校验失败：{location}") from exc
    return result


def write_document_resource(package, semantic, run_dir, filename="document-resource.json"):
    """Atomically persist a validated final resource and return its path."""
    run_dir = Path(run_dir)
    result = build_document_resource(package, semantic)
    target = run_dir / filename
    temporary = run_dir / f".{filename}.{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
