import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes, scenario_for_document_type
from document_and_text_data_resource_construction_system.semantic_view import (
    SemanticView, VIEW_HTML, VIEW_JS, semantic_batch_payload, semantic_view_payload,
)


class SemanticViewTests(unittest.TestCase):
    def test_single_document_uses_vertical_field_detail(self):
        package = SimpleNamespace(
            metadata=SimpleNamespace(document_category="试验报告", document_id="doc-1",
                                     filename="系统试验报告.pdf"),
            blocks=[],
        )
        nodes = empty_graph_nodes("试验报告")
        title = next(node for node in nodes if node["name"] == "标题")
        title["values"] = [{"value": "系统试验报告", "evidence_block_ids": [], "confidence": 0.98}]
        semantic = {
            "schema_version": "3.0",
            "document_id": "doc-1",
            "document_type": "试验报告",
            "scenario": scenario_for_document_type("试验报告"),
            "nodes": nodes,
            "edges": [],
        }
        payload = semantic_view_payload(package, semantic)
        self.assertEqual(payload["view_mode"], "detail")
        self.assertEqual(len(payload["documents"]), 1)
        self.assertEqual(payload["documents"][0]["document_name"], package.metadata.filename)
        self.assertEqual(payload["columns"][0]["field_name"], "文档名称")
        self.assertEqual(len(payload["columns"]), 20)
        self.assertIn("当前文档业务语义", VIEW_HTML)
        self.assertNotIn("字段组</th>", VIEW_HTML)
        self.assertIn("column.field_name", VIEW_JS)
        self.assertIn("renderSingleDocument", VIEW_JS)
        self.assertIn("semantic-field-row", VIEW_JS)
        component = SemanticView(payload)
        self.assertEqual(component.value["documents"][0]["document_type"], "试验报告")

    def test_batch_payload_keeps_upload_order_and_model_summary(self):
        def package(name, document_id):
            nodes = empty_graph_nodes("试验报告")
            summary = next(node for node in nodes if node["name"] == "摘要")
            summary["values"] = [{"value": f"{name}的大模型摘要", "evidence_block_ids": [],
                                  "confidence": 0.95}]
            semantic = {"schema_version": "3.0", "document_id": document_id,
                        "document_type": "试验报告", "completion_status": "complete",
                        "nodes": nodes, "edges": []}
            return SimpleNamespace(
                metadata=SimpleNamespace(document_category="试验报告", document_id=document_id,
                                         filename=name),
                blocks=[], semantic_json=semantic,
            )
        first, second = package("第一份.pdf", "doc-1"), package("第二份.pdf", "doc-2")
        payload = semantic_batch_payload([{"package": first}, {"package": second}])
        self.assertEqual(payload["view_mode"], "summary")
        self.assertEqual([row["document_name"] for row in payload["documents"]],
                         ["第一份.pdf", "第二份.pdf"])
        summary_column = next(column for column in payload["columns"] if column["field_name"] == "摘要")
        values = payload["documents"][0]["fields"][summary_column["field_code"]]["values"]
        self.assertEqual(values[0]["value"], "第一份.pdf的大模型摘要")
        self.assertIn("renderBatchTable", VIEW_JS)

    def test_summary_payload_for_one_document_still_uses_table_mode(self):
        package = SimpleNamespace(
            metadata=SimpleNamespace(document_category="试验报告", document_id="doc-1",
                                     filename="单份报告.pdf"),
            blocks=[], semantic_json=None,
        )
        payload = semantic_batch_payload([{"package": package}])
        self.assertEqual(len(payload["documents"]), 1)
        self.assertEqual(payload["view_mode"], "summary")
        self.assertIn("payload.view_mode === 'summary'", VIEW_JS)

    def test_internal_folder_upload_prefix_is_hidden(self):
        package = SimpleNamespace(
            metadata=SimpleNamespace(document_category="试验报告", document_id="doc-prefix",
                                     filename="__grdir__958cafb6bf3a_1_试验报告.pdf"),
            blocks=[], semantic_json=None,
        )
        payload = semantic_view_payload(package)
        self.assertEqual(payload["documents"][0]["document_name"], "试验报告.pdf")
        name_column = next(column for column in payload["columns"]
                           if column["field_name"] == "文档名称")
        values = payload["documents"][0]["fields"][name_column["field_code"]]["values"]
        self.assertEqual(values[0]["value"], "试验报告.pdf")


if __name__ == "__main__":
    unittest.main()
