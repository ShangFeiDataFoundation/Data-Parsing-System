from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.models import DocumentBlock, Entity, Evidence
from document_and_text_data_resource_construction_system.quality import QualityEvaluator


class QualityEvaluatorTests(unittest.TestCase):
    def test_missing_maintenance_fields_require_review(self):
        block = DocumentBlock("p1-b1", 1, "text", "Aircraft Model: A320-200")
        entity = Entity(
            "ent-1",
            "aircraft_model",
            "A320-200",
            "A320-200",
            0.9,
            "test",
            Evidence("doc-1", "p1-b1", 1, block.text),
        )
        issues, score, status = QualityEvaluator().evaluate([block], [entity])
        codes = {issue.issue_code for issue in issues}
        self.assertIn("MISSING_REQUEST_NUMBER", codes)
        self.assertIn("MISSING_ISSUE", codes)
        self.assertLess(score, 100)
        self.assertEqual(status, "pending_review")

    def test_empty_parse_is_rejected(self):
        issues, score, status = QualityEvaluator().evaluate([], [])
        self.assertEqual(status, "rejected")
        self.assertEqual(score, 70.0)
        self.assertEqual(issues[0].issue_code, "NO_CONTENT")


if __name__ == "__main__":
    unittest.main()

