import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.document_resource import (
    build_document_resource,
    write_document_resource,
)
from document_and_text_data_resource_construction_system.models import (
    DocumentBlock,
    DocumentMetadata,
    ResourcePackage,
)
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes


class DocumentResourceTests(unittest.TestCase):
    def setUp(self):
        blocks = [
            DocumentBlock("b1", 1, "title", "C919气象雷达故障报告",
                          attributes={"section_path": ["C919气象雷达故障报告"]}),
            DocumentBlock(
                "b2", 1, "text",
                "飞机下降穿云期间，气象雷达图像消失约6秒，随后自动恢复。",
                attributes={"section_path": ["2 故障现象"]},
            ),
        ]
        self.package = ResourcePackage(
            metadata=DocumentMetadata(
                document_id="doc-test",
                filename="fault-report.docx",
                sha256="a" * 64,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                size_bytes=1234,
                source_system="页面上传",
                business_stage="operation",
                document_category="故障报告",
                parser_name="native-docx-parser",
                parser_version="0.2.0",
            ),
            blocks=blocks,
            markdown="# C919气象雷达故障报告\n\n## 2 故障现象\n\n" + blocks[1].text,
            entities=[],
            relations=[],
            quality_issues=[],
            quality_score=.95,
            review_status="pending_review",
            processing_info={
                "classification": {
                    "confidence": .98,
                    "reason": "标题和正文均描述故障。",
                }
            },
        )
        nodes = empty_graph_nodes("故障报告")
        fault = next(node for node in nodes if node["name"] == "问题与风险")
        fault["values"] = [{
            "value": "气象雷达图像消失",
            "evidence_block_ids": ["b2"],
            "confidence": .97,
            "record_id": "fault-001",
        }]
        duration = next(node for node in nodes if node["name"] == "关键参数")
        duration["values"] = [{
            "value": "约6秒",
            "evidence_block_ids": ["b2"],
            "confidence": .96,
            "record_id": "fault-001",
        }]
        self.semantic = {
            "schema_version": "3.0",
            "document_id": "doc-test",
            "document_type": "故障报告",
            "scenario": "统一文档业务语义",
            "model": "test-model",
            "summaries": ["气象雷达发生短暂间歇性失效。"],
            "nodes": nodes,
            "edges": [],
            "completion_status": "complete",
        }

    def test_original_content_is_immediately_followed_by_enrichment(self):
        result = build_document_resource(self.package, self.semantic)
        self.assertEqual(result["schema_version"], "1.0")
        self.assertEqual(result["content_reference"]["path"], "document.md")
        contents = result["document_enrichment"]["enriched_contents"]
        self.assertEqual(len(contents), 1)
        self.assertEqual(contents[0]["original_content"]["text"], self.package.blocks[1].text)
        facts = contents[0]["semantic_enrichment"]["key_facts"]
        self.assertEqual([fact["field_name"] for fact in facts], ["关键参数", "问题与风险"])
        duration = facts[0]
        self.assertEqual(duration["original_value"], "约6秒")
        self.assertEqual(duration["normalized_value"], 6)
        self.assertEqual(duration["unit"], "秒")
        self.assertEqual(contents[0]["semantic_enrichment"]["records"][0]["record_id"], "fault-001")

    def test_deliverable_contains_no_graph_or_layout_fields(self):
        result = build_document_resource(self.package, self.semantic)

        def keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from keys(child)

        all_keys = set(keys(result))
        self.assertFalse({"nodes", "edges", "bbox", "x0", "y0", "x1", "y1"} & all_keys)

    def test_validated_file_is_written(self):
        with tempfile.TemporaryDirectory() as temp:
            path = write_document_resource(self.package, self.semantic, Path(temp))
            self.assertEqual(path.name, "document-resource.json")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["resource_id"], "doc-test")


if __name__ == "__main__":
    unittest.main()
