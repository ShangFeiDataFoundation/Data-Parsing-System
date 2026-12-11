from __future__ import annotations

from document_and_text_data_resource_construction_system.models import DocumentBlock, Entity, QualityIssue


class QualityEvaluator:
    REQUIRED_FOR_MAINTENANCE = {
        "request_number": "缺少维修申请编号",
        "aircraft_model": "缺少飞机型号",
        "issue": "缺少问题描述",
        "required_action": "缺少要求措施",
    }

    def evaluate(
        self, blocks: list[DocumentBlock], entities: list[Entity], category: str = 'auto'
    ) -> tuple[list[QualityIssue], float, str]:
        issues: list[QualityIssue] = []
        if not blocks:
            issues.append(QualityIssue("NO_CONTENT", "critical", "未解析到任何文档内容。"))

        entity_types = {entity.entity_type for entity in entities}
        maintenance_categories = {'工作单卡', '维修记录', '故障报告', '技术记录本'}
        is_maintenance = category in maintenance_categories or category == 'maintenance_request' or (category == 'auto' and bool(
            entity_types.intersection({"request_number", "aircraft_model", "issue", "required_action"})
        ))
        if is_maintenance:
            for entity_type, message in self.REQUIRED_FOR_MAINTENANCE.items():
                if entity_type not in entity_types:
                    issues.append(QualityIssue(f"MISSING_{entity_type.upper()}", "warning", message))

        for entity in entities:
            if not entity.evidence.source_text or entity.evidence.block_id == "unknown":
                issues.append(
                    QualityIssue(
                        "MISSING_EVIDENCE",
                        "critical",
                        f"实体 {entity.entity_type} 缺少原文证据。",
                        entity.evidence.block_id,
                    )
                )
            if entity.confidence < 0.75:
                issues.append(
                    QualityIssue(
                        "LOW_CONFIDENCE",
                        "warning",
                        f"实体 {entity.entity_type} 置信度较低：{entity.confidence:.2f}",
                        entity.evidence.block_id,
                    )
                )

        penalty = sum(30 if issue.severity == "critical" else 8 for issue in issues)
        score = max(0.0, round(100.0 - penalty, 1))
        review_status = "rejected" if any(i.severity == "critical" for i in issues) else (
            "pending_review" if issues else "auto_approved"
        )
        return issues, score, review_status
