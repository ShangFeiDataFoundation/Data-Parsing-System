from pathlib import Path
import base64
import json
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from document_and_text_data_resource_construction_system.pipeline import PipelineOptions, TextResourcePipeline


class PipelineTests(unittest.TestCase):
    def test_current_folder_upload_name_falls_back_to_original_filename(self):
        pipeline = TextResourcePipeline(Path(tempfile.mkdtemp()))
        self.assertEqual(
            pipeline._uploaded_relative_name("__grdir__958cafb6bf3a_1_试验报告.pdf"),
            "试验报告.pdf",
        )

    def test_native_pipeline_writes_resource_package(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            input_file = temp_root / "request.txt"
            input_file.write_text(
                "Request Number: SR-1\nAircraft Model: A320-200\n"
                "Issue Description: Engine vibration observed.\n"
                "Required Action: Inspect the engine mount immediately.",
                encoding="utf-8",
            )
            project = temp_root / "project"
            project.mkdir()
            package, run_dir = TextResourcePipeline(project).process(
                input_file, PipelineOptions(engine="native", document_category="需求规范")
            )
            output = run_dir / "resource.json"
            self.assertTrue(output.exists())
            saved = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(saved["metadata"]["parser_name"], "native-text-parser")
            self.assertTrue(package.entities)
            self.assertTrue(all(entity.evidence.document_id for entity in package.entities))

    def test_batch_recurses_sorts_skips_and_isolates_failures(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            uploads = temp_root / "uploads"
            nested = uploads / "nested"
            nested.mkdir(parents=True)
            (uploads / "a-bad.docx").write_bytes(b"not a valid docx archive")
            (uploads / "b-good.md").write_text("# Good\n\nStructured text", encoding="utf-8")
            (uploads / "ignored.exe").write_bytes(b"not a document")
            (nested / "c-good.txt").write_text("Nested document", encoding="utf-8")
            project = temp_root / "project"
            project.mkdir()

            result = TextResourcePipeline(project).process_batch(
                [uploads, uploads / "b-good.md"],
                PipelineOptions(engine="native", document_category="需求规范"),
            )

            self.assertEqual(
                [item.relative_path for item in result.items],
                ["uploads/a-bad.docx", "uploads/b-good.md", "uploads/ignored.exe",
                 "uploads/nested/c-good.txt"],
            )
            self.assertEqual(len(result.succeeded), 2)
            self.assertEqual(len(result.failed), 1)
            self.assertEqual(len(result.skipped), 1)
            self.assertIn("不支持的文件类型", result.skipped[0].error)
            self.assertEqual(
                result.succeeded[1].package.processing_info["source_relative_path"],
                "uploads/nested/c-good.txt",
            )

    def test_batch_restores_browser_folder_relative_path_and_original_name(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            relative = "资料/子目录/report.txt"
            encoded = base64.urlsafe_b64encode(relative.encode()).decode().rstrip("=")
            uploaded = temp_root / f"__grdir__{len(encoded)}_{encoded}_report.txt"
            uploaded.write_text("Folder upload", encoding="utf-8")
            project = temp_root / "project"
            project.mkdir()

            result = TextResourcePipeline(project).process_batch(
                [uploaded], PipelineOptions(engine="native", document_category="需求规范")
            )

            self.assertEqual(result.succeeded[0].relative_path, relative)
            self.assertEqual(result.succeeded[0].package.metadata.filename, "report.txt")

    def test_short_upload_manifest_preserves_long_paths_without_becoming_a_document(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            batch_id = "a81f3c"
            first_name = f"__grdir__{batch_id}_0_需求规格说明书.txt"
            second_name = f"__grdir__{batch_id}_1_故障报告.txt"
            (temp_root / first_name).write_text("Software requirements", encoding="utf-8")
            (temp_root / second_name).write_text("Failure report", encoding="utf-8")
            first_relative = "测试/很长的中文子目录/商用飞机机载健康监测系统软件需求规格说明书_模拟测试.txt"
            second_relative = "测试/C919机载气象雷达间歇性失效故障报告_语义抽取测试.txt"
            manifest = temp_root / f"__grdir_manifest__{batch_id}.json"
            manifest.write_text(json.dumps({
                "version": 1,
                "files": {
                    first_name: first_relative,
                    second_name: second_relative,
                },
            }, ensure_ascii=False), encoding="utf-8")
            project = temp_root / "project"
            project.mkdir()

            result = TextResourcePipeline(project).process_batch(
                [temp_root / first_name, temp_root / second_name, manifest],
                PipelineOptions(engine="native", document_category="需求规范"),
            )

            self.assertEqual(len(result.items), 2)
            self.assertEqual(
                [item.relative_path for item in result.succeeded],
                [second_relative, first_relative],
            )
            self.assertEqual(
                {item.package.metadata.filename for item in result.succeeded},
                {Path(first_relative).name, Path(second_relative).name},
            )
            self.assertFalse(any("manifest" in item.relative_path for item in result.items))

    def test_type_classification_failure_keeps_structured_markdown(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            input_file = temp_root / "document.txt"
            input_file.write_text("Structured content remains available.", encoding="utf-8")
            project = temp_root / "project"
            project.mkdir()

            result = TextResourcePipeline(project).process_batch(
                [input_file], PipelineOptions(engine="native", document_category="auto")
            )

            self.assertEqual(len(result.succeeded), 1)
            package = result.succeeded[0].package
            self.assertIn("Structured content", package.markdown)
            self.assertEqual(
                package.processing_info["classification"]["document_type"], "待识别"
            )
            self.assertEqual(
                package.processing_info["classification"]["review_status"],
                "classification_failed",
            )


if __name__ == "__main__":
    unittest.main()

