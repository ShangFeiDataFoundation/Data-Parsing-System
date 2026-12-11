import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.classification import (
    ClassificationOptions,
    DOCUMENT_TYPES,
    build_classification_excerpt,
    classify_document,
    test_model_connection,
)


class DocumentClassificationTests(unittest.TestCase):
    def test_document_type_enum_is_complete_and_unique(self):
        self.assertEqual(len(DOCUMENT_TYPES), len(set(DOCUMENT_TYPES)))
        self.assertEqual(len(DOCUMENT_TYPES), 26)
        self.assertEqual(DOCUMENT_TYPES[0], "需求规范")
        self.assertEqual(DOCUMENT_TYPES[-1], "规章标准")
        self.assertIn("维修手册", DOCUMENT_TYPES)
        self.assertIn("线路图", DOCUMENT_TYPES)
        self.assertNotIn("其他", DOCUMENT_TYPES)

    def test_excerpt_samples_long_document_without_exceeding_budget(self):
        markdown = "# 标题\n" + "A" * 8000 + "\n# 中部标题\n" + "B" * 18000 + "\n结尾证据"
        excerpt = build_classification_excerpt(markdown, 12000)
        self.assertLessEqual(len(excerpt), 12000)
        self.assertIn("# 标题", excerpt)
        self.assertIn("# 中部标题", excerpt)
        self.assertIn("结尾证据", excerpt)

    def test_model_classification_uses_fixed_json_result(self):
        result = {
            "document_type": "需求规范",
            "confidence": 0.96,
            "reason": "正文以可验证的需求条款为主体。",
            "evidence": ["系统应记录状态"],
        }
        response = httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result, ensure_ascii=False)}}]},
        )
        with patch("httpx.Client.post", return_value=response) as post:
            actual = classify_document(
                "需求规格说明书.docx",
                "# 软件需求规格说明书\n系统应记录状态。",
                ClassificationOptions("https://example.org/v1", "test-model", "SECRET"),
            )
        self.assertEqual(actual["document_type"], "需求规范")
        self.assertEqual(actual["source"], "model")
        self.assertNotIn("SECRET", json.dumps(actual, ensure_ascii=False))
        request = post.call_args.kwargs["json"]
        self.assertEqual(request["response_format"], {"type": "json_object"})
        self.assertIn("需求规范", request["messages"][0]["content"])

    def test_invalid_type_is_repaired_once(self):
        invalid = httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": '{"document_type":"质量报告"}'}}]},
        )
        valid = httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content":
                '{"document_type":"不合格品报告","confidence":0.8,"reason":"包含不合格处置","evidence":[]}'}}]},
        )
        with patch("httpx.Client.post", side_effect=[invalid, valid]) as post:
            result = classify_document(
                "ncr.docx",
                "不合格品报告及处置结论",
                ClassificationOptions("https://example.org/v1", "test-model", "secret"),
            )
        self.assertEqual(result["document_type"], "不合格品报告")
        self.assertEqual(post.call_count, 2)

    def test_auto_classification_requires_key(self):
        with self.assertRaisesRegex(ValueError, "API 密钥"):
            classify_document(
                "test.txt",
                "测试报告",
                ClassificationOptions("https://example.org/v1", "test-model", ""),
            )

    def test_connection_check_verifies_chat_json_mode(self):
        response = httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}]},
        )
        with patch("httpx.Client.post", return_value=response) as post:
            message = test_model_connection(
                "https://example.org/v1", "test-model", "SECRET"
            )
        self.assertIn("连接成功", message)
        request = post.call_args.kwargs["json"]
        self.assertEqual(request["max_tokens"], 32)
        self.assertEqual(request["response_format"], {"type": "json_object"})

    def test_connection_check_reports_invalid_key_without_response_body(self):
        response = httpx.Response(401, text="sensitive provider response")
        with patch("httpx.Client.post", return_value=response):
            with self.assertRaisesRegex(Exception, "API 密钥无效") as raised:
                test_model_connection("https://example.org/v1", "test-model", "BAD")
        self.assertNotIn("sensitive provider response", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
