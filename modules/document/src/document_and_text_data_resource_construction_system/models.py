from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class BoundingBox:
    x0: float
    y0: float
    x1: float
    y1: float

    @classmethod
    def from_value(cls, value: Any) -> Optional["BoundingBox"]:
        if value is None:
            return None
        if isinstance(value, dict):
            keys = ("x0", "y0", "x1", "y1")
            if all(key in value for key in keys):
                return cls(*(float(value[key]) for key in keys))
        if isinstance(value, (list, tuple)):
            if len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
                return cls(*(float(v) for v in value))
            if len(value) >= 4 and all(
                isinstance(point, (list, tuple)) and len(point) >= 2 for point in value
            ):
                xs = [float(point[0]) for point in value]
                ys = [float(point[1]) for point in value]
                return cls(min(xs), min(ys), max(xs), max(ys))
        return None


@dataclass
class DocumentMetadata:
    document_id: str
    filename: str
    sha256: str
    media_type: str
    size_bytes: int
    source_system: str = "demo-upload"
    business_stage: str = "unspecified"
    security_level: str = "internal"
    document_category: str = "auto"
    parser_name: str = ""
    parser_version: str = ""


@dataclass
class DocumentBlock:
    block_id: str
    page_number: int
    block_type: str
    text: str
    bbox: Optional[BoundingBox] = None
    confidence: Optional[float] = None
    reading_order: int = 0
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class Evidence:
    document_id: str
    block_id: str
    page_number: int
    source_text: str
    bbox: Optional[BoundingBox] = None


@dataclass
class Entity:
    entity_id: str
    entity_type: str
    value: str
    normalized_value: str
    confidence: float
    extractor: str
    evidence: Evidence


@dataclass
class Relation:
    relation_id: str
    relation_type: str
    source_entity_id: str
    target_entity_id: str
    confidence: float


@dataclass
class QualityIssue:
    issue_code: str
    severity: str
    message: str
    block_id: Optional[str] = None


@dataclass
class ParseResult:
    parser_name: str
    parser_version: str
    blocks: list[DocumentBlock]
    markdown: str
    warnings: list[str] = field(default_factory=list)
    visual_paths: list[str] = field(default_factory=list)
    raw_summary: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResourcePackage:
    metadata: DocumentMetadata
    blocks: list[DocumentBlock]
    markdown: str
    entities: list[Entity]
    relations: list[Relation]
    quality_issues: list[QualityIssue]
    quality_score: float
    review_status: str
    processing_warnings: list[str] = field(default_factory=list)
    visual_paths: list[str] = field(default_factory=list)
    processing_info: dict[str, Any] = field(default_factory=dict)
    semantic_json: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
