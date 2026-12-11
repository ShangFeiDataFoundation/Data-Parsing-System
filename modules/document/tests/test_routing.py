import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.parsers.auto import AutoParser
from document_and_text_data_resource_construction_system.parsers.markitdown import MarkItDownParser


class RoutingTests(unittest.TestCase):
    def test_office_and_html_use_markitdown_in_auto_mode(self):
        parser = AutoParser()
        expected = {
            "report.docx": "markitdown",
            "page.html": "markitdown",
            "slides.pptx": "markitdown",
            "sheet.xlsx": "markitdown",
            "notes.md": "native",
            "scan.png": "pp-structurev3",
        }
        for filename, engine in expected.items():
            with self.subTest(filename=filename):
                self.assertEqual(parser.effective_engine(Path(filename)), engine)

    def test_pdf_text_probe_routes_text_and_scan_differently(self):
        parser = AutoParser()
        with patch.object(parser, "_pdf_has_usable_text", return_value=True):
            self.assertEqual(parser.effective_engine(Path("text.pdf")), "markitdown")
        with patch.object(parser, "_pdf_has_usable_text", return_value=False):
            self.assertEqual(parser.effective_engine(Path("scan.pdf")), "pp-structurev3")

    def test_pdf_text_probe_uses_real_page_content(self):
        import pymupdf

        parser = AutoParser()
        with tempfile.TemporaryDirectory() as temp:
            text_pdf = Path(temp) / "text.pdf"
            scan_pdf = Path(temp) / "scan.pdf"

            document = pymupdf.open()
            document.new_page().insert_text(
                (40, 60), "Maintenance manual inspection procedure C919"
            )
            document.save(text_pdf)
            document.close()

            document = pymupdf.open()
            document.new_page().draw_rect((20, 20, 300, 300))
            document.save(scan_pdf)
            document.close()

            self.assertTrue(parser._pdf_has_usable_text(text_pdf))
            self.assertFalse(parser._pdf_has_usable_text(scan_pdf))

    def test_markitdown_result_is_normalized_for_existing_pipeline(self):
        class FakeConversion:
            text_content = "# 维修手册\n\n## 拆卸步骤\n\n1. 断开电源。"

        class FakeConverter:
            def convert(self, path):
                return FakeConversion()

        parser = MarkItDownParser()
        parser._converter = FakeConverter()
        result = parser.parse(Path("manual.docx"))

        self.assertEqual(result.parser_name, "markitdown")
        self.assertIn("# 维修手册", result.markdown)
        self.assertEqual(result.blocks[0].block_type, "title")
        self.assertFalse(result.raw_summary["ocr_used"])


if __name__ == "__main__":
    unittest.main()
