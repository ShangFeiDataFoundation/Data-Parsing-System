import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.semantic_graph import graph_payload
from document_and_text_data_resource_construction_system.semantic_taxonomy import (
    DOCUMENT_TYPE_SCENARIOS,
    SCENARIO_TEMPLATES,
    empty_graph_nodes,
    scenario_for_document_type,
)


class SemanticTaxonomyTests(unittest.TestCase):
    def test_every_document_type_maps_to_one_complete_two_level_template(self):
        self.assertEqual(set(DOCUMENT_TYPE_SCENARIOS), set(DOCUMENT_TYPES))
        for document_type in DOCUMENT_TYPES:
            scenario = scenario_for_document_type(document_type)
            self.assertIn(scenario, SCENARIO_TEMPLATES)
            nodes = empty_graph_nodes(document_type)
            self.assertTrue(nodes)
            self.assertEqual(len({node['node_id'] for node in nodes}), len(nodes))
            self.assertTrue(all(node['values'] == [] for node in nodes))

    def test_all_document_types_share_the_same_unified_fields(self):
        expected = [
            '文档标识', '内容概览', '核心业务',
        ]
        self.assertEqual(list(SCENARIO_TEMPLATES['统一文档业务语义']), expected)
        templates = [empty_graph_nodes(document_type) for document_type in DOCUMENT_TYPES]
        first_ids = [node['node_id'] for node in templates[0]]
        self.assertTrue(all([node['node_id'] for node in nodes] == first_ids for nodes in templates))

    def test_graph_nodes_are_exactly_current_scenario_fields_and_keep_empty_values(self):
        package = SimpleNamespace(
            metadata=SimpleNamespace(document_category='故障报告', document_id='doc-fault'),
            blocks=[])
        payload = graph_payload(package)
        expected = empty_graph_nodes('故障报告')
        self.assertEqual([node['id'] for node in payload['nodes']],
                         [node['node_id'] for node in expected])
        self.assertTrue(all(node['empty'] for node in payload['nodes']))
        self.assertTrue(all(node['display_label'].endswith('\n无') for node in payload['nodes']))
        self.assertEqual(payload['scenario'], '统一文档业务语义')

    def test_old_semantic_result_requires_reextraction(self):
        package = SimpleNamespace(
            metadata=SimpleNamespace(document_category='需求规范', document_id='doc-1'),
            blocks=[])
        payload = graph_payload(package, {'schema_version': '2.1', 'document_id': 'doc-1'})
        self.assertIn('重新执行语义抽取', payload['message'])
        self.assertFalse(payload['edges'])


if __name__ == '__main__':
    unittest.main()
