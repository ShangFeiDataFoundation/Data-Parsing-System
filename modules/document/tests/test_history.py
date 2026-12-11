import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from document_and_text_data_resource_construction_system.history import DocumentHistory
from document_and_text_data_resource_construction_system.pipeline import PipelineOptions, TextResourcePipeline
from document_and_text_data_resource_construction_system.ui import build_app, history_page_number


class HistoryTests(unittest.TestCase):
    def test_pagination_bounds_and_no_page_input(self):
        self.assertEqual(history_page_number(0, 1), (1, 1))
        self.assertEqual(history_page_number(11, 1, -1), (1, 3))
        self.assertEqual(history_page_number(11, 1, 1), (2, 3))
        self.assertEqual(history_page_number(11, 3, 1), (3, 3))
        self.assertEqual(history_page_number(11, 3, -1), (2, 3))
        self.assertEqual(history_page_number(5, 3, -1), (1, 1))
        with tempfile.TemporaryDirectory() as temp:
            app = build_app(Path(temp))
            self.assertFalse(any(c['props'].get('label') == '历史列表页码'
                                 for c in app.config['components']))

    def test_restore_hide_persistence_and_artifacts_retained(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pipeline = TextResourcePipeline(root)
            package, run = pipeline.process(
                ROOT / 'samples' / 'maintenance_request.txt',
                PipelineOptions(engine='native', document_category='需求规范'),
            )
            package.semantic_json = {'completion_status': 'complete', 'summary': 'test'}
            pipeline._save(package, run)
            (run / 'semantic.json').write_text(json.dumps(package.semantic_json), encoding='utf-8')
            history = DocumentHistory(root)
            records = history.list()
            self.assertEqual(len(records), 1)
            restored, restored_path = history.load(records[0]['id'])
            self.assertEqual(restored.to_dict(), package.to_dict())
            self.assertEqual(restored_path, run)
            app = build_app(root)
            functions = {fn.fn.__name__: fn.fn for fn in app.fns.values()}
            for renderable in app.renderables:
                for cell in renderable.fn.__closure__ or ():
                    value = cell.cell_contents
                    if callable(value) and hasattr(value, '__name__'):
                        functions[value.__name__] = value
            values = functions['restore_history'](run.name)
            self.assertEqual(values[3][0].to_dict(), package.to_dict())
            self.assertIsNone(values[5])
            self.assertIsNone(values[6])
            self.assertIn('旧版语义结果', values[7])
            self.assertFalse(values[10]['visible'])
            self.assertTrue(values[11]['visible'])
            self.assertTrue(values[-2]['interactive'])
            request = functions['request_remove'](run.name)
            self.assertEqual(request[0], run.name)
            self.assertTrue(request[1]['visible'])
            # Requesting removal does not change history until confirmed.
            self.assertEqual(len(history.list()), 1)
            functions['confirm_remove'](run.name)
            self.assertEqual(DocumentHistory(root).list(), [])
            self.assertTrue((run / 'resource.json').exists())
            self.assertTrue((run / 'original' / package.metadata.filename).exists())
            self.assertTrue((run / 'semantic.json').exists())
            with self.assertRaises(ValueError):
                history.load(run.name)

    def test_invalid_paths_and_corrupt_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            history = DocumentHistory(root)
            for name in ['..', '../escape', 'x\\escape', str(root)]:
                with self.assertRaises(ValueError):
                    history.run_path(name)
            bad = root / 'data' / 'runs' / 'bad'
            bad.mkdir(parents=True)
            (bad / 'resource.json').write_text('{bad', encoding='utf-8')
            self.assertEqual(history.list(), [])


if __name__ == '__main__':
    unittest.main()
