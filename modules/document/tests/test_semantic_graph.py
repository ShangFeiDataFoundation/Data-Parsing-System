import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from document_and_text_data_resource_construction_system.semantic_graph import GRAPH_JS, SemanticGraph, graph_payload
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes


class SemanticGraphTests(unittest.TestCase):
    def setUp(self):
        self.package = SimpleNamespace(
            metadata=SimpleNamespace(document_category='故障报告', document_id='doc1'),
            blocks=[SimpleNamespace(block_id='b1', page_number=2, block_type='table',
                                    text='<script>raw</script>')],
        )

    def test_current_graph_values_edges_and_evidence(self):
        nodes = empty_graph_nodes('故障报告')
        code = next(node for node in nodes if node['name'] == '问题与风险')
        source = next(node for node in nodes if node['name'] == '引用依据')
        code['values'] = [{'value': 'WXR 34-43-01', 'evidence_block_ids': ['b1'],
                           'confidence': .98, 'record_id': 'b1-r1'}]
        data = {'schema_version': '3.0', 'document_id': 'doc1', 'nodes': nodes,
                'edges': [{'source_node_id': code['node_id'], 'target_node_id': source['node_id'],
                           'relation_type': '来源于', 'evidence_block_ids': ['b1'],
                           'confidence': .97, 'record_id': 'b1-r1'}]}
        payload = graph_payload(self.package, data)
        code_payload = next(node for node in payload['nodes'] if node['id'] == code['node_id'])
        self.assertFalse(code_payload['empty'])
        self.assertIn('WXR 34-43-01', code_payload['display_label'])
        self.assertEqual(payload['edges'][0]['source_name'], '问题与风险')
        self.assertEqual(payload['evidence']['b1']['text'], '<script>raw</script>')

    def test_component_is_reusable_and_uses_local_library(self):
        component = SemanticGraph(graph_payload(None), load_library=True)
        self.assertIn('cytoscape', component.head)
        self.assertIn("watch('value'", GRAPH_JS)
        self.assertIn('textContent', GRAPH_JS)

    def test_same_record_edges_are_aggregated_by_field_pair_and_unique_record(self):
        nodes = empty_graph_nodes('故障报告')
        code = next(node for node in nodes if node['name'] == '关键参数')
        level = next(node for node in nodes if node['name'] == '问题与风险')
        edges = []
        for row in range(1, 5):
            code['values'].append({'value': f'CODE-{row}', 'record_id': f'b1-r{row}'})
            level['values'].append({'value': f'LEVEL-{row}', 'record_id': f'b1-r{row}'})
            edges.append({
                'source_node_id': code['node_id'], 'target_node_id': level['node_id'],
                'relation_type': '同一记录', 'record_id': f'b1-r{row}',
                'evidence_block_ids': ['b1'], 'confidence': .95,
            })
        # A model-produced reverse edge for the first row must not increase ×4 to ×5.
        edges.append({
            'source_node_id': level['node_id'], 'target_node_id': code['node_id'],
            'relation_type': '同一记录', 'record_id': 'b1-r1',
            'evidence_block_ids': ['b1'], 'confidence': .9,
        })
        data = {'schema_version': '3.0', 'document_id': 'doc1', 'nodes': nodes, 'edges': edges}
        payload = graph_payload(self.package, data)
        self.assertEqual(payload['raw_edge_count'], 5)
        self.assertEqual(len(payload['edges']), 1)
        edge = payload['edges'][0]
        self.assertEqual(edge['display_label'], '表格同行关联（4条）')
        self.assertEqual(edge['record_count'], 4)
        self.assertEqual([record['record_id'] for record in edge['records']],
                         ['b1-r1', 'b1-r2', 'b1-r3', 'b1-r4'])
        self.assertEqual(edge['records'][0]['source_values'], ['CODE-1'])
        self.assertEqual(edge['records'][0]['target_values'], ['LEVEL-1'])
        self.assertTrue(edge['symmetric'])

    def test_repeated_named_relations_are_collapsed_to_one_visual_edge(self):
        nodes = empty_graph_nodes('故障报告')
        source = next(node for node in nodes if node['name'] == '处理措施')
        target = next(node for node in nodes if node['name'] == '结果与结论')
        edges = [
            {
                'source_node_id': source['node_id'],
                'target_node_id': target['node_id'],
                'relation_type': '验证',
                'evidence_block_ids': ['b1'],
                'confidence': .9 + index / 100,
            }
            for index in range(3)
        ]
        data = {'schema_version': '3.0', 'document_id': 'doc1', 'nodes': nodes, 'edges': edges}
        payload = graph_payload(self.package, data)
        self.assertEqual(payload['raw_edge_count'], 3)
        self.assertEqual(len(payload['edges']), 1)
        self.assertEqual(payload['edges'][0]['display_label'], '验证（3条）')
        self.assertEqual(payload['edges'][0]['relation_count'], 3)
        self.assertEqual(payload['edges'][0]['evidence_block_ids'], ['b1'])


if __name__ == '__main__':
    unittest.main()
