from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.parsers.paddle import PPStructureV3Parser


class PaddleAdapterTests(unittest.TestCase):
    def test_result_json_unwraps_current_paddle_result(self):
        class FakeResult:
            json = {"res": {"page_index": None, "parsing_res_list": []}}

        payload = PPStructureV3Parser()._result_json(FakeResult())

        self.assertIn("parsing_res_list", payload)
        self.assertIsNone(payload["page_index"])

    def test_maps_layout_result_to_unified_blocks(self):
        payload = {
            "page_index": 0,
            "parsing_res_list": [
                {
                    "block_label": "title",
                    "block_content": "Maintenance Request",
                    "block_bbox": [10, 20, 300, 60],
                    "block_score": 0.98,
                    "block_order": 1,
                },
                {
                    "block_label": "text",
                    "block_content": "Request Number: MR-2026-001",
                    "block_bbox": [[10, 80], [400, 80], [400, 110], [10, 110]],
                    "block_score": 0.95,
                    "block_order": None,
                },
            ],
        }

        blocks = PPStructureV3Parser()._extract_layout_blocks(payload, 1, 0)

        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0].block_type, "title")
        self.assertEqual(blocks[1].text, "Request Number: MR-2026-001")
        self.assertEqual(blocks[1].bbox.x1, 400.0)
        self.assertEqual(blocks[1].reading_order, 2)
        self.assertAlmostEqual(blocks[0].confidence, 0.98)

    def test_falls_back_to_ocr_lines(self):
        payload = {
            "overall_ocr_res": {
                "rec_texts": ["Aircraft Model", "A320-200"],
                "rec_boxes": [[10, 20, 150, 45], [160, 20, 280, 45]],
                "rec_scores": [0.91, 0.94],
            }
        }

        blocks = PPStructureV3Parser()._extract_ocr_blocks(payload, 1, 0)

        self.assertEqual([block.text for block in blocks], ["Aircraft Model", "A320-200"])
        self.assertAlmostEqual(blocks[1].confidence, 0.94)


if __name__ == "__main__":
    unittest.main()
