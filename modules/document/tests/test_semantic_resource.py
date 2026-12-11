import copy
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from document_and_text_data_resource_construction_system.models import DocumentBlock
from document_and_text_data_resource_construction_system.pipeline import TextResourcePipeline, PipelineOptions
from document_and_text_data_resource_construction_system.semantic import (
    SCHEMA, _merge_results, extract_semantics, ModelOptions, SemanticExtractionError,
    validate_result,
)
from document_and_text_data_resource_construction_system.semantic_input import (
    resource_input, build_resources, model_input, scoped_resource,
)
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes, scenario_for_document_type


def model_response(resource=None, status=200, truncated=False):
    if truncated:
        return httpx.Response(status, json={'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]})
    if resource and resource.get('schema_version') == 'semantic-input/1.0':
        document_type = resource.get('document', {}).get('document_type', '需求规范')
        blocks = resource.get('source_blocks', [])
    else:
        document_type = resource.get('metadata', {}).get('document_category', '需求规范') if resource else '需求规范'
        blocks = resource.get('blocks', []) if resource else []
    nodes = empty_graph_nodes(document_type)
    if resource:
        nodes[0]['values'] = [
            {'value': block['block_id'], 'evidence_block_ids': [block['block_id']], 'confidence': .95}
            for block in blocks
        ]
    data = {'document_type': document_type, 'scenario': scenario_for_document_type(document_type),
            'summary': None, 'nodes': nodes, 'edges': []}
    return httpx.Response(status, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(data)}}]})


class ResourceInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        p = self.root / 'test.txt'
        p.write_text('软件需求说明\nC919 shall support logging.', encoding='utf-8')
        self.package, self.run = TextResourcePipeline(self.root / 'project').process(
            p, PipelineOptions(document_category='需求规范')
        )
        self.options = ModelOptions('https://api.deepseek.com', 'deepseek-flash', 'PRIVATE-TEST-KEY', True)

    def tearDown(self):
        self.temp.cleanup()

    def test_compact_model_input_excludes_local_resource_details(self):
        self.package.semantic_json = {'old': 'MUST-NOT-SEND'}
        original = self.package.to_dict()
        expected = copy.deepcopy(original); expected.pop('semantic_json')
        requests = []
        def respond(client, url, headers, json):
            resource = __import__('json').loads(json['messages'][1]['content'])
            requests.append((resource, json)); return model_response(resource)
        with patch('httpx.Client.post', autospec=True, side_effect=respond):
            result = extract_semantics(self.package, self.options)
        sent = requests[0][0]
        self.assertEqual(sent['schema_version'], 'semantic-input/1.0')
        self.assertEqual(sent['document']['document_id'], expected['metadata']['document_id'])
        self.assertEqual(sent['document']['document_type'], '需求规范')
        self.assertEqual(sent['known_attributes']['block_count'], len(expected['blocks']))
        self.assertIn(expected['blocks'][0]['block_id'], sent['content_markdown'])
        self.assertIn(expected['blocks'][0]['text'], sent['content_markdown'])
        for local_only in ('metadata', 'blocks', 'markdown', 'entities', 'relations',
                           'quality_issues', 'processing_info', 'semantic_json'):
            self.assertNotIn(local_only, sent)
        self.assertNotIn('text', sent['source_blocks'][0])
        self.assertEqual(requests[0][1]['max_tokens'], 8192)
        self.assertEqual(requests[0][1]['thinking'], {'type': 'disabled'})
        self.assertIn('禁止输出“同一记录”关系', requests[0][1]['messages'][0]['content'])
        relation_enum = SCHEMA['properties']['edges']['items']['properties']['relation_type']['enum']
        self.assertNotIn('同一记录', relation_enum)
        self.assertEqual(self.package.to_dict(), original)
        self.assertEqual(result['input_mode'], 'compact_semantic_input')
        self.assertEqual(result['completion_status'], 'complete')

    def test_explicit_first_stage_resource_json_builds_compact_input(self):
        source = resource_input(self.package)
        source['processing_info']['input_marker'] = 'DO-NOT-SEND-PROCESSING'
        source['blocks'][0]['text'] = 'loaded-from-resource-json-content'
        requests = []

        def respond(client, url, headers, json):
            resource = __import__('json').loads(json['messages'][1]['content'])
            requests.append(resource)
            return model_response(resource)

        with patch('httpx.Client.post', autospec=True, side_effect=respond):
            extract_semantics(self.package, self.options, source_resource=source)
        self.assertNotIn('processing_info', requests[0])
        self.assertNotIn('DO-NOT-SEND-PROCESSING', requests[0]['content_markdown'])
        self.assertIn('loaded-from-resource-json-content', requests[0]['content_markdown'])

        wrong = copy.deepcopy(source)
        wrong['metadata']['document_id'] = 'another-document'
        with self.assertRaises(ValueError):
            extract_semantics(self.package, self.options, source_resource=wrong)

    def test_long_table_rows_and_attributes_preserved(self):
        cells = [['编号', '内容']] + [[f'R{i}', 'C919 要求正常工作。'*30] for i in range(80)]
        block = {'block_id': 'p1-b1', 'page_number': 1, 'block_type': 'table',
                 'text': '\n'.join('| ' + ' | '.join(r) + ' |' for r in cells),
                 'bbox': {'x0': 1, 'y0': 2, 'x1': 3, 'y1': 4}, 'confidence': .9, 'reading_order': 0,
                 'attributes': {'cells': cells, 'section_path': ['需求'], 'custom': 'preserve'}}
        resource = resource_input(self.package); resource['blocks'] = [block]; resource['markdown'] = block['text']
        original = copy.deepcopy(resource)
        prompt = model_input(resource)
        self.assertNotIn('cells', json.dumps(prompt, ensure_ascii=False))
        self.assertNotIn('bbox', json.dumps(prompt, ensure_ascii=False))
        self.assertIn(block['text'], prompt['content_markdown'])
        batches = build_resources(resource)
        self.assertGreater(len(batches), 1)
        data_rows = [row for batch in batches for b in batch['blocks'] for row in b['attributes']['cells'][1:]]
        self.assertEqual(data_rows, cells[1:])
        self.assertEqual(resource, original)
        for batch in batches:
            b = batch['blocks'][0]
            self.assertEqual(b['bbox'], block['bbox'])
            self.assertEqual(b['attributes']['custom'], 'preserve')
            self.assertEqual(batch['metadata'], resource['metadata'])

    def test_top_level_batches_use_four_workers_and_merge_in_source_order(self):
        self.package.blocks = [
            DocumentBlock(f'p1-b{index+1}', 1, 'text', f'block-{index}-' + 'x' * 6000)
            for index in range(6)
        ]
        self.package.markdown = '\n\n'.join(block.text for block in self.package.blocks)
        source = resource_input(self.package)
        self.assertGreater(len(build_resources(source)), 1)

        lock = threading.Lock()
        release = threading.Event()
        active = 0
        maximum_active = 0

        def respond(client, url, headers, json):
            nonlocal active, maximum_active
            resource = __import__('json').loads(json['messages'][1]['content'])
            with lock:
                active += 1
                maximum_active = max(maximum_active, active)
                if active == 4:
                    release.set()
            try:
                if not release.wait(3):
                    raise AssertionError('四个并发请求未全部启动')
                return model_response(resource)
            finally:
                with lock:
                    active -= 1

        with patch('httpx.Client.post', autospec=True, side_effect=respond):
            result = extract_semantics(self.package, self.options, source_resource=source)

        self.assertEqual(maximum_active, 4)
        self.assertEqual(result['completion_status'], 'complete')
        evidence_order = [value['evidence_block_ids'][0] for value in result['nodes'][0]['values']]
        self.assertEqual(evidence_order, [block.block_id for block in self.package.blocks])

    def test_linked_entities_relations_and_quality_scoped(self):
        resource = resource_input(self.package)
        resource['entities'] = [{'entity_id': 'e1', 'evidence': {'block_id': 'p1-b1', 'bbox': {'x0':1}}, 'value': 'C919'},
                                {'entity_id': 'e2', 'evidence': {'block_id': 'p2-b2'}, 'value': 'engine'}]
        resource['relations'] = [{'relation_id': 'rel1', 'source_entity_id': 'e1', 'target_entity_id': 'e2'}]
        resource['quality_issues'] = [{'block_id': None, 'message': 'global'}, {'block_id':'p1-b1', 'message':'local'}, {'block_id':'p2-b2', 'message':'other'}]
        batch = scoped_resource(resource, [resource['blocks'][0]])
        self.assertEqual(batch['entities'], resource['entities'])
        self.assertEqual(batch['relations'], resource['relations'])
        self.assertEqual(batch['batch_context']['external_entity_ids'], ['e2'])
        self.assertEqual(len(batch['quality_issues']), 2)

    def use_two_blocks(self):
        self.package.blocks = [DocumentBlock('p1-b1',1,'text','C919 first requirement.'),
                               DocumentBlock('p1-b2',1,'text','C919 second requirement.')]
        self.package.markdown = '\n\n'.join(b.text for b in self.package.blocks)

    def test_truncation_splits_and_resume_avoids_parent_request(self):
        self.use_two_blocks(); folder = self.run / 'semantic_batches'; calls = []
        def respond(client, url, headers, json):
            resource = __import__('json').loads(json['messages'][1]['content']); calls.append(resource)
            return model_response(resource, truncated=len(resource['source_blocks']) == 2)
        with patch('httpx.Client.post', autospec=True, side_effect=respond):
            result = extract_semantics(self.package, self.options, checkpoint_dir=folder)
        self.assertEqual(len(calls),3)
        self.assertEqual(result['completed_batches'],2)
        self.assertEqual(result['completion_status'],'complete')
        self.assertEqual(result['input_mode'],'compact_semantic_input_fragments')
        values = result['nodes'][0]['values']
        self.assertEqual({r['evidence_block_ids'][0] for r in values},{'p1-b1','p1-b2'})
        with patch('httpx.Client.post', side_effect=AssertionError('must not repeat completed requests')):
            resumed = extract_semantics(self.package, self.options, checkpoint_dir=folder)
        self.assertEqual(resumed['resumed_batches'],2)
        self.assertEqual(resumed['nodes'],result['nodes'])
        for p in folder.glob('*.json'):
            self.assertNotIn(self.options.api_key,p.read_text(encoding='utf-8'))

    def test_invalid_evidence_fails_without_model_retry(self):
        self.use_two_blocks()
        folder = self.run / 'semantic_batches'
        calls = []

        def respond(client, url, headers, json):
            calls.append(copy.deepcopy(json))
            resource = __import__('json').loads(json['messages'][1]['content'])
            response = model_response(resource)
            payload = response.json()
            data = __import__('json').loads(payload['choices'][0]['message']['content'])
            data['nodes'][0]['values'][0]['evidence_block_ids'] = ['invented-block']
            payload['choices'][0]['message']['content'] = __import__('json').dumps(data)
            return httpx.Response(200, json=payload)

        with patch('httpx.Client.post', autospec=True, side_effect=respond):
            with self.assertRaises(SemanticExtractionError) as caught:
                extract_semantics(self.package, self.options, checkpoint_dir=folder)
        self.assertEqual(len(calls), 1)
        self.assertIn('证据区块不存在', str(caught.exception))
        self.assertIn('未自动重试', str(caught.exception))
        self.assertIsNone(caught.exception.partial_result)

    def test_invalid_minimum_fragment_reports_safe_reason(self):
        self.package.blocks = [DocumentBlock('p1-b1', 1, 'text', 'x')]
        self.package.markdown = 'x'
        data = {'document_type': '需求规范', 'scenario': '统一文档业务语义', 'summary': None,
                'nodes': [{'node_id': 'DO-NOT-LEAK', 'name': 'unexpected', 'category': 'bad',
                           'values': [{'value': 'PRIVATE-TEST-KEY',
                           'evidence_block_ids': ['p1-b1'], 'confidence': .9}]}], 'edges': []}
        response = httpx.Response(200, json={'choices': [{'finish_reason': 'stop',
                                 'message': {'content': json.dumps(data)}}]})
        with patch('httpx.Client.post', return_value=response) as post:
            with self.assertRaises(SemanticExtractionError) as caught:
                extract_semantics(self.package, self.options)
        self.assertEqual(post.call_count, 1)
        self.assertIn('枚举节点不完整或顺序错误', str(caught.exception))
        self.assertNotIn('PRIVATE-TEST-KEY', str(caught.exception))
        self.assertNotIn('DO-NOT-LEAK', str(caught.exception))

    def test_partial_failure_preserved_and_resume_finishes(self):
        self.use_two_blocks(); folder = self.run / 'semantic_batches'
        old = {'old_complete': True}; self.package.semantic_json = old
        first = scoped_resource(resource_input(self.package), [self.package.to_dict()['blocks'][0]])
        with patch('httpx.Client.post', side_effect=[model_response(truncated=True),model_response(first),model_response(status=500)]):
            with self.assertRaises(SemanticExtractionError) as caught:
                extract_semantics(self.package,self.options,checkpoint_dir=folder)
        error = caught.exception
        self.assertEqual(error.partial_result['completion_status'],'partial')
        self.assertEqual(error.partial_result['completed_batches'],1)
        self.assertTrue(Path(error.partial_path).is_file())
        self.assertEqual(self.package.semantic_json,old)
        with patch('httpx.Client.post', return_value=model_response()) as post:
            result = extract_semantics(self.package,self.options,checkpoint_dir=folder)
        self.assertEqual(post.call_count,1)
        self.assertEqual(result['completion_status'],'complete')
        self.assertEqual(result['resumed_batches'],1)

    def test_minimum_fragment_terminates_without_accepting_truncated_json(self):
        self.package.blocks = [DocumentBlock('p1-b1',1,'text','C919')]; self.package.markdown = 'C919'
        with patch('httpx.Client.post', return_value=model_response(truncated=True)) as post:
            with self.assertRaises(SemanticExtractionError) as caught:
                extract_semantics(self.package,self.options)
        self.assertEqual(post.call_count,1)
        self.assertIsNone(caught.exception.partial_result)

    def test_model_change_invalidates_checkpoint(self):
        folder = self.run / 'semantic_batches'
        with patch('httpx.Client.post', return_value=model_response()) as post:
            extract_semantics(self.package,self.options,checkpoint_dir=folder)
            changed = ModelOptions(self.options.base_url,'different-model','NEW-KEY',True)
            extract_semantics(self.package,changed,checkpoint_dir=folder)
        self.assertEqual(post.call_count,2)

    def test_202_is_not_misreported_as_bad_credentials(self):
        with patch('httpx.Client.post', return_value=model_response(status=202)):
            with self.assertRaises(SemanticExtractionError) as caught:
                extract_semantics(self.package,self.options)
        self.assertIn('未返回同步模型结果',str(caught.exception))

    def test_multicolumn_table_values_are_automatically_linked_to_unique_cells(self):
        nodes = empty_graph_nodes('故障报告')
        code_node = next(node for node in nodes if node['category'] == '核心业务' and node['name'] == '关键参数')
        source_node = next(node for node in nodes if node['category'] == '核心业务' and node['name'] == '问题与风险')
        code_node['values'] = [{
            'value': 'WXR 34-43-01', 'evidence_block_ids': ['p1-b12'], 'confidence': .98,
        }]
        data = {'document_type': '故障报告', 'scenario': '统一文档业务语义', 'summary': None,
                'nodes': nodes, 'edges': []}
        block = {'block_id': 'p1-b12', 'block_type': 'table', 'attributes': {'cells': [
            ['记录来源', '故障代码', '时间'], ['中央维护系统', 'WXR 34-43-01', '14:32'],
        ]}}
        validate_result(data, {'p1-b12'}, '故障报告', [block])
        self.assertEqual(code_node['values'][0]['record_id'], 'p1-b12-r1')
        self.assertEqual(code_node['values'][0]['source_location']['table_column'], 2)
        source_node = next(node for node in data['nodes']
                           if node['category'] == '核心业务' and node['name'] == '问题与风险')
        source_node['values'] = [{
            'value': '中央维护系统', 'evidence_block_ids': ['p1-b12'], 'confidence': .99,
        }]
        validate_result(data, {'p1-b12'}, '故障报告', [block])
        self.assertEqual(source_node['values'][0]['record_id'], 'p1-b12-r1')
        self.package.metadata.document_category = '故障报告'
        merged = _merge_results(self.package, self.options, [data])
        same_record_edges = [edge for edge in merged['edges']
                             if edge['relation_type'] == '同一记录']
        self.assertEqual(len(same_record_edges), 1)
        self.assertEqual(same_record_edges[0]['record_id'], 'p1-b12-r1')

    def test_ui_displays_partial_then_resumes_without_overwriting_old_complete(self):
        from document_and_text_data_resource_construction_system.ui import build_app
        app = build_app(self.root)
        handler = next(fn.fn for fn in app.fns.values() if fn.fn.__name__ == 'process_semantics')
        self.use_two_blocks()
        self.package.semantic_json = {'old_complete': True}
        (self.run / 'semantic.json').write_text('{"old_complete":true}',encoding='utf-8')
        state = (self.package,str(self.run))
        (self.run / 'resource.json').write_text(
            json.dumps(self.package.to_dict(), ensure_ascii=False), encoding='utf-8')
        first = scoped_resource(resource_input(self.package),[self.package.to_dict()['blocks'][0]])
        with patch('httpx.Client.post',side_effect=[model_response(truncated=True),model_response(first),model_response(status=500)]):
            output = handler(state,self.options.base_url,self.options.model,self.options.api_key)
        self.assertEqual(json.loads(output[1])['completion_status'],'partial')
        self.assertIn('未全部完成',output[0])
        self.assertTrue(output[2].endswith('document-resource.partial.json'))
        self.assertEqual(json.loads((self.run/'semantic.json').read_text())['old_complete'],True)
        with patch('httpx.Client.post',return_value=model_response()) as post:
            complete = handler(state,self.options.base_url,self.options.model,self.options.api_key)
        self.assertEqual(post.call_count,1)
        self.assertEqual(json.loads(complete[1])['completion_status'],'complete')
        self.assertEqual(self.package.semantic_json['completion_status'],'complete')
        self.assertTrue(complete[2].endswith('document-resource.json'))
        self.assertTrue((self.run/'document-resource.json').is_file())
        self.assertNotIn('。。',complete[0])


if __name__ == '__main__':
    unittest.main()
