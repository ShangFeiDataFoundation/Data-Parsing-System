from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.extractors.rules import RuleBasedExtractor
from document_and_text_data_resource_construction_system.models import DocumentBlock


class RuleExtractorTests(unittest.TestCase):
    def test_extracts_fields_from_ppstructure_html_table(self):
        block = DocumentBlock(
            "p1-b1",
            1,
            "table",
            "<table><tr><td>Request Number</td><td>SR-2026-0147</td></tr>"
            "<tr><td>Aircraft Model</td><td>A320-200</td></tr>"
            "<tr><td>Issue Description</td></tr>"
            "<tr><td>Abnormal engine vibration was reported.</td></tr>"
            "<tr><td>REQUIREDACTION</td></tr>"
            "<tr><td>Inspect the left engine mount immediately.</td></tr></table>",
        )

        entities, relations = RuleBasedExtractor().extract("doc-1", [block], "")
        by_type = {entity.entity_type: entity.value for entity in entities}

        self.assertEqual(by_type["request_number"], "SR-2026-0147")
        self.assertEqual(by_type["aircraft_model"], "A320-200")
        self.assertIn("vibration", by_type["issue"].lower())
        self.assertIn("inspect", by_type["required_action"].lower())
        self.assertTrue(relations)

    def setUp(self):
        text = """AIRCRAFT MAINTENANCE SERVICE REQUEST
Request Number: SR-2026-0147
Aircraft Model: A320-200
Registration Number: N482AC
Priority: High
Issue Description: Abnormal vibration was reported at the left engine mount.
Required Action: Perform visual inspection and torque verification.
Assigned Technician: Michael Reed"""
        self.blocks = [
            DocumentBlock(f"p1-b{i}", 1, "text", line, reading_order=i)
            for i, line in enumerate(text.splitlines(), start=1)
        ]
        self.text = text

    def test_extracts_expected_fields_and_evidence(self):
        entities, relations = RuleBasedExtractor().extract("doc-test", self.blocks, self.text)
        values = {entity.entity_type: entity.normalized_value for entity in entities}
        self.assertEqual(values["request_number"], "SR-2026-0147")
        self.assertEqual(values["aircraft_model"], "A320-200")
        self.assertEqual(values["registration_number"], "N482AC")
        self.assertEqual(values["priority"], "HIGH")
        self.assertIn("left engine mount", values["component"].lower())
        self.assertTrue(all(entity.evidence.source_text for entity in entities))
        relation_types = {relation.relation_type for relation in relations}
        self.assertIn("has_registration", relation_types)
        self.assertIn("addresses_issue", relation_types)


if __name__ == "__main__":
    unittest.main()
