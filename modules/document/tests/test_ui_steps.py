import json
from datetime import date
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from document_and_text_data_resource_construction_system.ui import (
    APP_CSS,
    FOLDER_DROP_JS,
    MASKED_API_KEY,
    RuntimeModelConfig,
    build_app,
)
from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.pipeline import (
    PipelineOptions,
    TextResourcePipeline,
)
from document_and_text_data_resource_construction_system.semantic_taxonomy import (
    empty_graph_nodes,
    scenario_for_document_type,
)


class StepPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = build_app(ROOT)
        cls.functions = {fn.fn.__name__: fn.fn for fn in cls.app.fns.values()}

    def test_removed_controls_and_initial_pages(self):
        components = self.app.config['components']
        self.assertFalse(any(c['type'] == 'gallery' for c in components))
        self.assertFalse(any(c['props'].get('label') == '敏感等级' for c in components))
        pages = {c['props'].get('elem_id'): c['props'] for c in components}
        self.assertTrue(pages['upload-page']['visible'])
        self.assertFalse(pages['parse-page']['visible'])
        self.assertFalse(pages['semantic-page']['visible'])
        self.assertFalse(pages['visual-page']['visible'])
        self.assertEqual(pages['nav-visual']['value'], '可视化展示')
        self.assertFalse(pages['nav-semantic']['interactive'])
        self.assertEqual(pages['nav-upload']['value'], '文档上传')
        self.assertEqual(pages['nav-parse']['value'], '结构化文本解析')
        self.assertEqual(pages['nav-semantic']['value'], '业务语义抽取')
        self.assertIn('#workflow-nav', APP_CSS)
        self.assertIn('#30418d', APP_CSS)

    def test_navigation_requires_content_and_preserves_state(self):
        with self.assertRaises(Exception):
            self.functions['show_semantic'](None)
        with self.assertRaises(Exception):
            self.functions['show_semantic']((SimpleNamespace(blocks=[]), 'run'))
        state = (SimpleNamespace(blocks=['content']), 'run')
        next_values = self.functions['show_semantic'](state)
        self.assertFalse(next_values[0]['visible'])
        self.assertFalse(next_values[1]['visible'])
        self.assertTrue(next_values[2]['visible'])
        self.assertEqual(next_values[6]['elem_classes'], ['nav-active'])
        previous = self.functions['show_upload']()
        self.assertTrue(previous[0]['visible'])
        self.assertFalse(previous[1]['visible'])
        self.assertEqual(state[0].blocks, ['content'])

    def test_begin_parse_routes_and_clears_stale_results(self):
        with self.assertRaises(Exception):
            self.functions['begin_parse'](None)
        values = self.functions['begin_parse']('document.pdf')
        self.assertIsNone(values[3])
        self.assertFalse(values[10]['visible'])
        self.assertTrue(values[11]['visible'])
        self.assertFalse(values[12]['visible'])
        self.assertFalse(values[-2]['interactive'])

    def test_parse_navigation_is_available_without_results(self):
        values = self.functions['show_parse']()
        self.assertEqual([value['visible'] for value in values[:3]], [False, True, False])

    def test_visual_navigation_without_result_shows_guide(self):
        values = self.functions['show_visual'](None, '{}')
        self.assertEqual([v['visible'] for v in values[:4]], [False, False, False, True])
        self.assertEqual(values[7]['elem_classes'], ['nav-active'])
        self.assertIn('请先完成结构化文本解析', values[8]['message'])
        self.assertEqual(values[8]['view_mode'], 'summary')
        self.assertEqual(values[9], {})
        self.assertIsNone(values[10])

    def test_visual_page_reads_and_displays_final_enriched_json(self):
        with tempfile.TemporaryDirectory() as temp:
            expected = {'schema_version': '1.0', 'resource_id': 'doc1'}
            Path(temp, 'document-resource.json').write_text(
                json.dumps(expected), encoding='utf-8'
            )
            Path(temp, 'semantic.json').write_text(semantic := json.dumps({
                'schema_version': '3.0', 'document_id': 'doc1',
                'completion_status': 'complete', 'nodes': [], 'edges': [],
            }), encoding='utf-8')
            package = SimpleNamespace(
                metadata=SimpleNamespace(
                    document_category='需求规范', document_id='doc1', filename='需求说明书.pdf'
                ),
                blocks=[],
            )
            values = self.functions['show_visual']((package, temp), semantic)
            self.assertEqual(values[9], expected)
            self.assertEqual(values[10], [
                str(Path(temp, 'downloads', '需求说明书_业务语义.json'))
            ])
            self.assertEqual(
                Path(values[10][0]).read_text(encoding='utf-8'), semantic
            )

    def test_visual_page_collects_one_semantic_json_per_document(self):
        with tempfile.TemporaryDirectory() as temp:
            records = []
            for index in range(2):
                run_dir = Path(temp, f'run-{index}')
                run_dir.mkdir()
                semantic = {
                    'schema_version': '3.0', 'document_id': f'doc-{index}',
                    'completion_status': 'complete', 'nodes': [], 'edges': [],
                }
                semantic_path = run_dir / 'semantic.json'
                semantic_path.write_text(json.dumps(semantic), encoding='utf-8')
                package = SimpleNamespace(
                    metadata=SimpleNamespace(
                        document_category='需求规范', document_id=f'doc-{index}',
                        filename=f'文档{index + 1}.pdf',
                    ),
                    blocks=[], semantic_json=semantic,
                )
                records.append({'package': package, 'run_dir': str(run_dir)})
            values = self.functions['show_visual'](
                (records[0]['package'], records[0]['run_dir']),
                json.dumps(records[0]['package'].semantic_json),
                {'items': records},
            )
            self.assertEqual(values[8]['view_mode'], 'summary')
            self.assertEqual(values[10], [
                str(Path(temp, 'run-0', 'downloads', '文档1_业务语义.json')),
                str(Path(temp, 'run-1', 'downloads', '文档2_业务语义.json')),
            ])

    def test_semantic_next_button_requires_parsed_content(self):
        button = next(c for c in self.app.config['components']
                      if c['props'].get('elem_id') == 'semantic-next')
        self.assertEqual(button['props']['value'], '下一步：业务语义抽取 →')
        self.assertFalse(button['props']['interactive'])
        update = self.functions['update_semantic_next']
        self.assertFalse(update(None)['interactive'])
        self.assertFalse(update((SimpleNamespace(blocks=[]), 'run'))['interactive'])
        self.assertTrue(update((SimpleNamespace(blocks=['content']), 'run'))['interactive'])

    def test_file_change_clears_results(self):
        values = self.functions['reset_document']()
        self.assertIsNone(values[3])
        self.assertFalse(values[8]['interactive'])

    def test_parse_page_only_shows_markdown_and_classification(self):
        components = self.app.config['components']
        labels = {c['props'].get('label') for c in components}
        elem_ids = {c['props'].get('elem_id') for c in components}
        values = {c['props'].get('value') for c in components if isinstance(c['props'].get('value'), str)}
        self.assertIn('Markdown 预览', labels)
        self.assertIn('Markdown 源码', labels)
        self.assertIn('classification-result', elem_ids)
        self.assertIn('document-list-panel', elem_ids)
        self.assertIn('document-detail-panel', elem_ids)
        self.assertNotIn('来源系统', labels)
        self.assertNotIn('下载完整资源包', labels)
        self.assertNotIn('resource.json', labels)
        self.assertNotIn('实体与证据', values)
        self.assertNotIn('质量检查', values)
        self.assertFalse(any('查看文档解析结果' in value for value in values))
        self.assertFalse(any('在这里配置一次' in value for value in values))

    def test_semantic_and_enriched_json_downloads_are_available(self):
        components = self.app.config['components']
        pages = {c['props'].get('elem_id'): c for c in components}
        downloads = [c for c in components
                     if c['props'].get('label') in {
                         '下载第三阶段业务语义 JSON（每份文档一个）',
                         '下载当前文档关键数据增强 JSON'
                     }]
        self.assertEqual(len(downloads), 2)

        def find(node, target):
            if node.get('id') == target:
                return node
            for child in node.get('children', []):
                found = find(child, target)
                if found is not None:
                    return found
            return None

        visual_page = find(self.app.config['layout'], pages['visual-page']['id'])
        semantic_page = find(self.app.config['layout'], pages['semantic-page']['id'])
        self.assertTrue(any(find(visual_page, item['id']) is not None for item in downloads))
        self.assertTrue(any(find(semantic_page, item['id']) is not None for item in downloads))
        self.assertTrue(any(
            c['props'].get('label') == '最终关键数据增强 JSON'
            for c in self.app.config['components']
        ))
        self.assertTrue(any(
            c['props'].get('label') == '下载第三阶段业务语义 JSON（每份文档一个）'
            for c in self.app.config['components']
        ))
        batch_download = next(
            c for c in self.app.config['components']
            if c['props'].get('label') == '下载第三阶段业务语义 JSON（每份文档一个）'
        )
        self.assertEqual(batch_download['props']['file_count'], 'multiple')

    def test_semantic_and_visual_pages_use_reusable_graph_component(self):
        components = self.app.config['components']
        primary = next(c for c in components if c['props'].get('elem_id') == 'semantic-graph-primary')
        visual = next(c for c in components if c['props'].get('elem_id') == 'semantic-graph-visual')
        self.assertIn('请先完成结构化文本解析', primary['props']['value']['message'])
        self.assertIn('请先完成结构化文本解析', visual['props']['value']['message'])
        self.assertNotIn('.semantic-field-group', APP_CSS)
        values = [c['props'].get('value') for c in components
                  if isinstance(c['props'].get('value'), str)]
        self.assertFalse(any('使用已解析的完整结构化 JSON' in value for value in values))
        self.assertFalse(any('复用“文档上传”阶段配置' in value for value in values))
        self.assertNotIn('semantic-config', {c['props'].get('elem_id') for c in components})

    def test_semantic_page_uses_document_master_detail_layout(self):
        elem_ids = {c['props'].get('elem_id') for c in self.app.config['components']}
        self.assertIn('semantic-workspace', elem_ids)
        self.assertIn('semantic-document-list-panel', elem_ids)
        self.assertIn('semantic-document-list-scroll', elem_ids)
        self.assertIn('semantic-result-panel', elem_ids)
        self.assertIn('#semantic-workspace', APP_CSS)
        submit = next(c for c in self.app.config['components']
                      if c['props'].get('elem_id') == 'semantic-submit')
        self.assertEqual(submit['props']['value'], '提取当前文档业务语义')
        submit_all = next(c for c in self.app.config['components']
                          if c['props'].get('elem_id') == 'semantic-submit-all')
        self.assertEqual(submit_all['props']['value'], '一键提取全部文档业务语义')
        self.assertIn('#semantic-heading', APP_CSS)
        self.assertNotIn('#semantic-actions', APP_CSS)
        self.assertIn('.document-list-processing', APP_CSS)

    def test_one_click_semantics_extracts_all_documents_and_skips_completed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pipeline = TextResourcePipeline(root / 'project')
            records = []
            for index in range(2):
                source = root / f'document-{index + 1}.txt'
                source.write_text(
                    f'软件需求说明 {index + 1}\nC919 shall support logging.',
                    encoding='utf-8',
                )
                package, run_dir = pipeline.process(
                    source, PipelineOptions(document_category='需求规范')
                )
                records.append({
                    'filename': source.name,
                    'file_type': 'TXT',
                    'document_type': '需求规范',
                    'status': 'success',
                    'error': '',
                    'package': package,
                    'run_dir': str(run_dir),
                    'semantic_status': 'pending',
                    'semantic_error': '',
                })
            batch = {'items': records}

            def respond(client, url, headers, json):
                resource = __import__('json').loads(json['messages'][1]['content'])
                document_type = resource['document']['document_type']
                nodes = empty_graph_nodes(document_type)
                blocks = resource.get('source_blocks', [])
                nodes[0]['values'] = [
                    {
                        'value': block['block_id'],
                        'evidence_block_ids': [block['block_id']],
                        'confidence': .95,
                    }
                    for block in blocks
                ]
                data = {
                    'document_type': document_type,
                    'scenario': scenario_for_document_type(document_type),
                    'summary': None,
                    'nodes': nodes,
                    'edges': [],
                }
                return httpx.Response(200, json={
                    'choices': [{
                        'finish_reason': 'stop',
                        'message': {'content': __import__('json').dumps(data)},
                    }]
                })

            with patch('httpx.Client.post', autospec=True, side_effect=respond) as post:
                stream = self.functions['process_all_semantics'](
                    batch, 0, 'https://api.example.com', 'test-model', 'test-key',
                    progress=lambda *args, **kwargs: None,
                )
                started = next(stream)
                self.assertIn('批量提取已开始', started[0])
                self.assertEqual(
                    [record['semantic_status'] for record in started[1]['items']],
                    ['processing', 'processing'],
                )
                first_completed = next(stream)
                self.assertEqual(
                    sorted(record['semantic_status']
                           for record in first_completed[1]['items']),
                    ['complete', 'processing'],
                )
                updates = [first_completed, *list(stream)]
                values = updates[-1]
            self.assertEqual(post.call_count, 2)
            self.assertIn('本轮成功 2 篇', values[0])
            self.assertTrue(all(
                record['semantic_status'] == 'complete' for record in records
            ))
            self.assertEqual(len(values[3]), 2)

            with patch('httpx.Client.post', autospec=True) as second_post:
                repeated = list(self.functions['process_all_semantics'](
                    values[1], 0, 'https://api.example.com', 'test-model', 'test-key',
                    progress=lambda *args, **kwargs: None,
                ))[-1]
            second_post.assert_not_called()
            self.assertIn('已完成跳过 2 篇', repeated[0])

    def test_api_defaults_without_key_or_automatic_consent(self):
        components = self.app.config['components']
        api = next(c for c in components if c['props'].get('label', '').startswith('API 基础地址'))
        model = next(c for c in components if c['props'].get('label') == '模型名称')
        key = next(c for c in components if c['props'].get('label', '').startswith('API 密钥'))
        self.assertFalse(any(c['props'].get('label', '').startswith('我确认有权') for c in components))
        self.assertEqual(api['props']['value'], 'https://api.deepseek.com')
        self.assertEqual(model['props']['value'], 'deepseek-flash')
        self.assertEqual(key['props']['value'], '')

    def test_document_classifier_controls_and_enum(self):
        components = self.app.config['components']
        category = next(c for c in components if c['props'].get('label') == '文档类型')
        choices = category['props']['choices']
        self.assertEqual(choices[0][1], 'auto')
        self.assertEqual([value for _, value in choices[1:]], list(DOCUMENT_TYPES))
        api = next(c for c in components if c['props'].get('label', '').startswith('API 基础地址'))
        model = next(c for c in components if c['props'].get('label') == '模型名称')
        key = next(c for c in components if c['props'].get('label', '').startswith('API 密钥'))
        self.assertEqual(api['props']['value'], 'https://api.deepseek.com')
        self.assertEqual(model['props']['value'], 'deepseek-flash')
        self.assertEqual(key['props']['value'], '')

    def test_folder_batch_upload_and_result_controls_are_present(self):
        components = self.app.config['components']
        uploader = next(c for c in components
                        if c['props'].get('elem_id') == 'batch-file-input')
        self.assertEqual(uploader['props']['file_count'], 'directory')
        self.assertIsNone(uploader['props'].get('file_types'))
        self.assertTrue(any(c['props'].get('elem_id') == 'document-list-scroll' for c in components))
        self.assertTrue(any(c['props'].get('elem_id') == 'semantic-document-list-scroll'
                            for c in components))
        self.assertFalse(any(c['props'].get('elem_id') == 'batch-report' for c in components))
        self.assertFalse(any(c['props'].get('label') == '查看文档' for c in components))
        self.assertIn('webkitGetAsEntry', FOLDER_DROP_JS)
        self.assertIn('__grdir_manifest__', FOLDER_DROP_JS)
        self.assertNotIn('btoa(', FOLDER_DROP_JS)

    def test_one_shared_api_settings_dialog_is_used_for_all_pages(self):
        components = self.app.config['components']
        settings = next(c for c in components if c['props'].get('elem_id') == 'model-settings-modal')
        gear = next(c for c in components if c['props'].get('elem_id') == 'model-settings-gear')
        test_button = next(c for c in components if c['props'].get('elem_id') == 'model-settings-test')
        self.assertEqual(gear['props']['value'], '⚙')
        self.assertEqual(test_button['props']['value'], '测试连接并保存')
        self.assertEqual(sum(c['props'].get('label', '').startswith('API 密钥') for c in components), 1)

        def descendants(node, target):
            if node.get('id') == target:
                return node
            for child in node.get('children', []):
                result = descendants(child, target)
                if result is not None:
                    return result
            return None

        container = descendants(self.app.config['layout'], settings['id'])
        for component in components:
            props = component['props']
            label = props.get('label', '')
            if label.startswith(('API 基础地址', 'API 密钥')) or label == '模型名称':
                self.assertIsNotNone(descendants(container, component['id']))
            if label.startswith('我确认有权') or props.get('value') == '提取业务语义':
                self.assertIsNone(descendants(container, component['id']))

    def test_runtime_model_config_reuses_and_replaces_key_in_memory(self):
        config = RuntimeModelConfig()
        first = config.save_verified('https://example.org/v1', 'model-a', 'SECRET')
        reused = config.resolve('https://api.deepseek.com', 'deepseek-flash', '')
        replaced = config.save_verified('https://second.example/v1', 'model-b', 'NEW-SECRET')
        self.assertEqual(first, ('https://example.org/v1', 'model-a', 'SECRET'))
        self.assertEqual(reused, first)
        self.assertEqual(config.resolve('', '', MASKED_API_KEY), replaced)
        self.assertEqual(replaced, ('https://second.example/v1', 'model-b', 'NEW-SECRET'))

    def test_runtime_model_config_persists_for_the_same_day_and_expires_next_day(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'daily-model-config.json'
            first_day = lambda: date(2026, 11, 6)
            next_day = lambda: date(2026, 11, 7)

            saved = RuntimeModelConfig(path, first_day)
            expected = ('https://example.org/v1', 'model-a', 'DAILY-SECRET')
            self.assertEqual(saved.save_verified(*expected), expected)
            self.assertTrue(path.is_file())
            if sys.platform == 'win32':
                self.assertNotIn('DAILY-SECRET', path.read_text(encoding='utf-8'))

            restarted = RuntimeModelConfig(path, first_day)
            self.assertEqual(restarted.resolve('', '', ''), expected)

            expired = RuntimeModelConfig(path, next_day)
            self.assertEqual(expired.resolve('', '', ''),
                             ('https://api.deepseek.com', 'deepseek-flash', ''))
            self.assertFalse(path.exists())

    def test_settings_dialog_saves_only_after_successful_connection_test(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = build_app(root)
            functions = {fn.fn.__name__: fn.fn for fn in app.fns.values()}
            verify = functions['verify_and_save_model_settings']
            config_path = root / 'data' / '.runtime' / 'daily-model-config.json'

            with patch(
                'document_and_text_data_resource_construction_system.ui.test_model_connection',
                side_effect=ValueError('测试失败'),
            ):
                status, key = verify('https://example.org/v1', 'model-a', 'SECRET')
            self.assertIn('连接失败', status)
            self.assertEqual(key, 'SECRET')
            self.assertFalse(config_path.exists())

            with patch(
                'document_and_text_data_resource_construction_system.ui.test_model_connection',
                return_value='模型连接成功。',
            ):
                status, key = verify('https://example.org/v1', 'model-a', 'SECRET')
            self.assertIn('已保存为今日共用配置', status)
            self.assertEqual(key, MASKED_API_KEY)
            self.assertTrue(config_path.is_file())


if __name__ == '__main__':
    unittest.main()
