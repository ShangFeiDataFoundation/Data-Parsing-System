from __future__ import annotations

import re
import uuid
from html import unescape
from dataclasses import dataclass

from document_and_text_data_resource_construction_system.extractors.base import SemanticExtractor
from document_and_text_data_resource_construction_system.models import DocumentBlock, Entity, Evidence, Relation


@dataclass(frozen=True)
class FieldRule:
    entity_type: str
    labels: tuple[str, ...]
    value_pattern: str = r"[^|\n]{1,180}"


class RuleBasedExtractor(SemanticExtractor):
    name = "aviation-form-rules-v0.1"

    FIELD_RULES = (
        FieldRule("request_number", ("Request Number", "Request No", "申请编号"), r"[A-Za-z0-9][A-Za-z0-9._/-]{2,40}"),
        FieldRule("submission_date", ("Submission Date", "提交日期"), r"[A-Za-z0-9, /.-]{4,40}"),
        FieldRule("requested_by", ("Requested By", "申请人")),
        FieldRule("department", ("Department", "部门")),
        FieldRule("aircraft_model", ("Aircraft Model", "飞机型号", "机型"), r"[A-Za-z0-9][A-Za-z0-9 ._/-]{1,40}"),
        FieldRule("registration_number", ("Registration Number", "Registration No", "飞机注册号", "登记号"), r"[A-Za-z0-9-]{2,30}"),
        FieldRule("location", ("Location", "地点")),
        FieldRule("priority", ("Priority", "优先级"), r"High|Medium|Low|高|中|低"),
        FieldRule("issue", ("Issue Description", "Problem Description", "故障描述", "问题描述"), r".{5,500}"),
        FieldRule("required_action", ("Required Action", "Corrective Action", "处置措施", "要求措施"), r".{5,500}"),
        FieldRule("assigned_technician", ("Assigned Technician", "Technician", "责任人", "维修人员")),
        FieldRule("target_completion_date", ("Target Completion Date", "计划完成日期"), r"[A-Za-z0-9, /.-]{4,40}"),
        FieldRule("approval_status", ("Approval Status", "审批状态")),
        FieldRule("component", ("Component", "Affected Component", "部件", "组件")),
    )

    def extract(
        self, document_id: str, blocks: list[DocumentBlock], markdown: str
    ) -> tuple[list[Entity], list[Relation]]:
        entities: list[Entity] = []
        occupied: set[tuple[str, str]] = set()
        searchable = self._make_searchable(blocks, markdown)

        for rule in self.FIELD_RULES:
            match = self._find_value(rule, searchable, blocks)
            if not match:
                continue
            value, block, confidence = match
            key = (rule.entity_type, value.casefold())
            if key in occupied:
                continue
            occupied.add(key)
            entities.append(self._entity(document_id, rule.entity_type, value, block, confidence))

        self._infer_entities_from_narrative(document_id, blocks, entities, occupied)
        relations = self._build_relations(entities)
        return entities, relations

    def _make_searchable(self, blocks: list[DocumentBlock], markdown: str) -> str:
        text = "\n".join(self._html_to_text(block.text) for block in blocks)
        markdown_text = self._html_to_text(markdown)
        return f"{text}\n{markdown_text}".replace("\r", "")

    def _html_to_text(self, value: str) -> str:
        """Turn Paddle's HTML tables into label/value text for extraction."""
        value = re.sub(
            r"</t[dh]>\s*<t[dh][^>]*>", ": ", value, flags=re.IGNORECASE
        )
        value = re.sub(r"</tr\s*>", "\n", value, flags=re.IGNORECASE)
        value = re.sub(r"</?(?:table|tbody|thead|tfoot|html|body)[^>]*>", "\n", value, flags=re.IGNORECASE)
        value = re.sub(r"<[^>]+>", "", value)
        value = unescape(value)
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n\s*\n+", "\n", value)
        return value.strip()

    def _find_value(
        self, rule: FieldRule, searchable: str, blocks: list[DocumentBlock]
    ) -> tuple[str, DocumentBlock, float] | None:
        # OCR often removes spaces from headings (for example
        # "REQUIREDACTION"). Treat spaces in known labels as optional.
        labels = "|".join(
            re.escape(label).replace(r"\ ", r"\s*") for label in rule.labels
        )
        patterns = (
            rf"(?:{labels})\s*[:：]\s*({rule.value_pattern})",
            rf"\|\s*(?:{labels})\s*\|\s*({rule.value_pattern}?)\s*\|",
            rf"(?:^|\n)\s*(?:{labels})\s*\n\s*({rule.value_pattern})(?:\n|$)",
        )
        for pattern in patterns:
            match = re.search(pattern, searchable, flags=re.IGNORECASE | re.MULTILINE)
            if match:
                value = self._clean_value(match.group(1), rule)
                if value:
                    return value, self._best_block(blocks, value, rule.labels), 0.88

        for index, block in enumerate(blocks):
            normalized = self._normalize_label(block.text)
            if any(self._normalize_label(label) == normalized for label in rule.labels):
                for candidate in blocks[index + 1:index + 4]:
                    value = self._clean_value(candidate.text, rule)
                    if value and not self._looks_like_label(value):
                        return value, candidate, 0.82
        return None

    def _clean_value(self, value: str, rule: FieldRule) -> str:
        value = re.sub(r"\s+", " ", value).strip(" |:\t")
        for other in self.FIELD_RULES:
            if other is rule:
                continue
            for label in other.labels:
                position = value.casefold().find(label.casefold())
                if position > 0:
                    value = value[:position].strip(" |:")
        return value[:500]

    def _normalize_label(self, value: str) -> str:
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.casefold())

    def _looks_like_label(self, value: str) -> bool:
        normalized = self._normalize_label(value)
        return any(
            self._normalize_label(label) == normalized
            for rule in self.FIELD_RULES
            for label in rule.labels
        )

    def _best_block(
        self, blocks: list[DocumentBlock], value: str, labels: tuple[str, ...]
    ) -> DocumentBlock:
        for block in blocks:
            if value.casefold() in block.text.casefold():
                return block
        for block in blocks:
            if any(label.casefold() in block.text.casefold() for label in labels):
                return block
        return blocks[0] if blocks else DocumentBlock("unknown", 1, "text", value)

    def _entity(
        self,
        document_id: str,
        entity_type: str,
        value: str,
        block: DocumentBlock,
        confidence: float,
    ) -> Entity:
        return Entity(
            entity_id=f"ent-{uuid.uuid4().hex[:10]}",
            entity_type=entity_type,
            value=value,
            normalized_value=self._normalize_value(entity_type, value),
            confidence=confidence,
            extractor=self.name,
            evidence=Evidence(
                document_id=document_id,
                block_id=block.block_id,
                page_number=block.page_number,
                source_text=block.text,
                bbox=block.bbox,
            ),
        )

    def _normalize_value(self, entity_type: str, value: str) -> str:
        value = re.sub(r"\s+", " ", value).strip()
        if entity_type in {"aircraft_model", "registration_number", "request_number"}:
            return value.upper()
        if entity_type == "priority":
            mapping = {"高": "HIGH", "中": "MEDIUM", "低": "LOW"}
            return mapping.get(value, value.upper())
        return value

    def _infer_entities_from_narrative(
        self,
        document_id: str,
        blocks: list[DocumentBlock],
        entities: list[Entity],
        occupied: set[tuple[str, str]],
    ) -> None:
        patterns = {
            "component": r"\b(?:left|right|forward|aft)?\s*(?:engine mount|landing gear|hydraulic pump|flight control|fuel pump)\b",
            "aircraft_model": r"\b(?:A3[0-9]{2}(?:-[0-9]{2,3})?|B7[0-9]{2}(?:-[0-9]{2,3})?|C919|ARJ21)\b",
        }
        for block in blocks:
            for entity_type, pattern in patterns.items():
                for match in re.finditer(pattern, block.text, flags=re.IGNORECASE):
                    value = match.group(0).strip()
                    key = (entity_type, value.casefold())
                    if key in occupied:
                        continue
                    occupied.add(key)
                    entities.append(self._entity(document_id, entity_type, value, block, 0.72))

    def _build_relations(self, entities: list[Entity]) -> list[Relation]:
        by_type: dict[str, list[Entity]] = {}
        for entity in entities:
            by_type.setdefault(entity.entity_type, []).append(entity)
        relations: list[Relation] = []

        def connect(source_type: str, relation_type: str, target_type: str, confidence: float) -> None:
            if by_type.get(source_type) and by_type.get(target_type):
                source = by_type[source_type][0]
                target = by_type[target_type][0]
                relations.append(
                    Relation(
                        relation_id=f"rel-{len(relations) + 1}",
                        relation_type=relation_type,
                        source_entity_id=source.entity_id,
                        target_entity_id=target.entity_id,
                        confidence=confidence,
                    )
                )

        connect("request_number", "concerns_aircraft", "aircraft_model", 0.9)
        connect("aircraft_model", "has_registration", "registration_number", 0.95)
        connect("issue", "affects_component", "component", 0.78)
        connect("required_action", "addresses_issue", "issue", 0.85)
        connect("assigned_technician", "assigned_to_request", "request_number", 0.9)
        return relations
