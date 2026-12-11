"""Reusable Cytoscape.js projection for schema 3.0 semantic graphs."""
from __future__ import annotations

import json
from pathlib import Path

import gradio as gr

from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes, scenario_for_document_type


_CYTOSCAPE_PATH = Path(__file__).with_name('static') / 'cytoscape-3.33.1.min.js'
_CYTOSCAPE_HEAD = '<script>' + _CYTOSCAPE_PATH.read_text(encoding='utf-8') + '</script>'

GRAPH_HTML = """
<section class="semantic-graph-shell">
  <div class="semantic-graph-toolbar">
    <div><strong>�ֶι�ϵͼ��</strong><span class="semantic-graph-status"></span></div>
    <div class="semantic-graph-actions">
      <label>����
        <select class="semantic-layout-select">
          <option value="cose">��ϵ����</option>
          <option value="circle">���β���</option>
          <option value="grid">���񲼾�</option>
          <option value="breadthfirst">���̲���</option>
        </select>
      </label>
      <button type="button" class="semantic-fit">��Ӧ����</button>
      <button type="button" class="semantic-fullscreen">ȫ��</button>
    </div>
  </div>
  <div class="semantic-graph-workspace">
    <div class="semantic-graph-canvas" aria-label="ҵ�������ֶι�ϵͼ"></div>
    <aside class="semantic-graph-sidebar">
      <section>
        <h3>�ڵ�/������</h3>
        <div class="semantic-selection-detail">����ڵ���ϵ�߲鿴���顣</div>
      </section>
      <section>
        <h3>ԭ��֤��</h3>
        <div class="semantic-evidence-detail">ѡ��ڵ���ϵ����ʾ��Ӧԭ�ġ�</div>
      </section>
    </aside>
  </div>
</section>
"""

GRAPH_CSS = """
.semantic-graph-shell { border: 1px solid #dce3ef; border-radius: 14px; overflow: hidden; background: #fff; }
.semantic-graph-toolbar { display: flex; justify-content: space-between; gap: 18px; align-items: center;
  padding: 14px 16px; background: #f4f7ff; border-bottom: 1px solid #dce3ef; }
.semantic-graph-toolbar strong { color: #22346f; font-size: 18px; }
.semantic-graph-status { margin-left: 12px; color: #69758a; font-size: 13px; }
.semantic-graph-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.semantic-graph-actions label { color: #59677c; font-size: 13px; }
.semantic-graph-actions select, .semantic-graph-actions button { margin-left: 5px; padding: 7px 10px;
  border: 1px solid #cfd8e8; border-radius: 7px; background: #fff; color: #33415b; cursor: pointer; }
.semantic-graph-workspace { display: grid; grid-template-columns: minmax(0, 1fr) 340px; min-height: 650px; }
.semantic-graph-canvas { width: 100%; min-height: 650px; background: #fbfcff; }
.semantic-graph-sidebar { border-left: 1px solid #e1e6ef; background: #fff; overflow: auto; max-height: 650px; }
.semantic-graph-sidebar section { padding: 17px; border-bottom: 1px solid #edf0f5; }
.semantic-graph-sidebar h3 { margin: 0 0 12px; color: #26375f; font-size: 16px; }
.semantic-detail-meta { color: #718096; font-size: 13px; margin: 4px 0 10px; }
.semantic-detail-item { padding: 10px 11px; margin: 8px 0; border-left: 3px solid #5268b4;
  border-radius: 6px; background: #f6f8fd; overflow-wrap: anywhere; }
.semantic-detail-item small { display: block; margin-top: 5px; color: #778399; }
.semantic-empty-value { color: #8a94a5; font-weight: 700; }
.semantic-evidence-card { margin: 9px 0; border: 1px solid #e1e6ef; border-radius: 8px; overflow: hidden; }
.semantic-evidence-card b { display: block; padding: 8px 10px; color: #405074; background: #f4f7fb; }
.semantic-evidence-card pre { margin: 0; padding: 11px; max-height: 230px; overflow: auto;
  white-space: pre-wrap; color: #303b4e; background: #fff; font-family: inherit; }
@media(max-width: 900px) {
  .semantic-graph-toolbar { align-items: flex-start; flex-direction: column; }
  .semantic-graph-workspace { grid-template-columns: 1fr; }
  .semantic-graph-sidebar { border-left: 0; border-top: 1px solid #e1e6ef; max-height: none; }
}
"""

GRAPH_JS = r"""
const canvas = element.querySelector('.semantic-graph-canvas');
const status = element.querySelector('.semantic-graph-status');
const selectionDetail = element.querySelector('.semantic-selection-detail');
const evidenceDetail = element.querySelector('.semantic-evidence-detail');
const layoutSelect = element.querySelector('.semantic-layout-select');
let cy = null;

function textElement(tag, text, className='') {
  const item = document.createElement(tag);
  if (className) item.className = className;
  item.textContent = text;
  return item;
}

function showEvidence(ids, payload) {
  evidenceDetail.replaceChildren();
  const unique = [...new Set(ids || [])];
  if (!unique.length) {
    evidenceDetail.append(textElement('span', '��ԭ��֤�ݡ�', 'semantic-empty-value'));
    return;
  }
  unique.forEach(id => {
    const block = (payload.evidence || {})[id];
    const card = document.createElement('div');
    card.className = 'semantic-evidence-card';
    card.append(textElement('b', block ? `${id} �� ����ҳ�� ${block.page_number}` : id));
    card.append(textElement('pre', block ? block.text : '��ǰ�ĵ����޷���λ��֤�����顣'));
    evidenceDetail.append(card);
  });
}

function showNode(node, payload) {
  const data = node.data();
  selectionDetail.replaceChildren();
  selectionDetail.append(textElement('b', data.name));
  selectionDetail.append(textElement('div', `�ֶ����${data.category}`, 'semantic-detail-meta'));
  const values = data.values || [];
  if (!values.length) {
    selectionDetail.append(textElement('div', '��', 'semantic-empty-value'));
    showEvidence([], payload);
    return;
  }
  const evidenceIds = [];
  values.forEach(value => {
    const item = document.createElement('div');
    item.className = 'semantic-detail-item';
    item.append(textElement('div', String(value.value)));
    const confidence = Number.isFinite(value.confidence) ? `${Math.round(value.confidence * 100)}%` : 'δ�ṩ';
    const record = value.record_id ? ` �� ��¼ ${value.record_id}` : '';
    item.append(textElement('small', `���Ŷ� ${confidence}${record}`));
    selectionDetail.append(item);
    (value.evidence_block_ids || []).forEach(id => evidenceIds.push(id));
  });
  showEvidence(evidenceIds, payload);
}

function showEdge(edge, payload) {
  const data = edge.data();
  selectionDetail.replaceChildren();
  selectionDetail.append(textElement('b', `${data.source_name} �� ${data.relation_type} �� ${data.target_name}`));
  const confidence = Number.isFinite(data.confidence) ? `${Math.round(data.confidence * 100)}%` : 'δ�ṩ';
  selectionDetail.append(textElement('div', `���Ŷȣ�${confidence}`, 'semantic-detail-meta'));
  if (data.record_id) selectionDetail.append(textElement('div', `������¼��${data.record_id}`, 'semantic-detail-item'));
  showEvidence(data.evidence_block_ids || [], payload);
}

function runLayout(name) {
  if (!cy) return;
  const options = {name, animate: true, fit: true, padding: 45};
  if (name === 'cose') Object.assign(options, {nodeRepulsion: 850000, idealEdgeLength: 150, edgeElasticity: 100});
  if (name === 'breadthfirst') Object.assign(options, {directed: true, spacingFactor: 1.35});
  cy.layout(options).run();
}

function renderGraph() {
  const payload = props.value || {};
  if (cy) cy.destroy();
  canvas.replaceChildren();
  selectionDetail.textContent = payload.message || '����ڵ���ϵ�߲鿴���顣';
  evidenceDetail.textContent = 'ѡ��ڵ���ϵ����ʾ��Ӧԭ�ġ�';
  const nodes = (payload.nodes || []).map(node => ({data: node}));
  const edges = (payload.edges || []).map(edge => ({data: edge}));
  status.textContent = `${payload.scenario || 'δȷ������'} �� ${nodes.length} ���ֶνڵ� �� ${edges.length} ����ϵ`;
  if (!window.cytoscape || !nodes.length) {
    canvas.append(textElement('div', payload.message || '���޿�չʾ��ͼ�ף�������������ȡ��', 'semantic-empty-value'));
    return;
  }
  cy = window.cytoscape({
    container: canvas,
    elements: [...nodes, ...edges],
    minZoom: 0.2, maxZoom: 3,
    style: [
      {selector: 'node', style: {
        'shape': 'round-rectangle', 'width': 138, 'height': 68, 'background-color': 'data(color)',
        'border-color': 'data(border_color)', 'border-width': 2, 'label': 'data(display_label)',
        'font-family': 'Segoe UI, Microsoft YaHei, sans-serif', 'font-size': 12, 'color': '#24324a',
        'text-wrap': 'wrap', 'text-max-width': 122, 'text-valign': 'center', 'text-halign': 'center'
      }},
      {selector: 'node[empty]', style: {'background-color': '#f4f5f7', 'border-color': '#c7ced9', 'color': '#7b8798'}},
      {selector: 'edge', style: {
        'curve-style': 'bezier', 'width': 1.8, 'line-color': '#8d9bb8', 'target-arrow-color': '#8d9bb8',
        'target-arrow-shape': 'triangle', 'arrow-scale': 0.8, 'label': 'data(relation_type)',
        'font-family': 'Segoe UI, Microsoft YaHei, sans-serif', 'font-size': 10, 'color': '#53617a',
        'text-rotation': 'autorotate', 'text-background-color': '#ffffff', 'text-background-opacity': 0.9,
        'text-background-padding': 3
      }},
      {selector: ':selected', style: {'border-color': '#ff8a34', 'border-width': 4, 'line-color': '#ff8a34', 'target-arrow-color': '#ff8a34'}}
    ],
    layout: {name: 'cose', animate: false, fit: true, padding: 45, nodeRepulsion: 850000, idealEdgeLength: 150}
  });
  cy.on('tap', 'node', event => showNode(event.target, payload));
  cy.on('tap', 'edge', event => showEdge(event.target, payload));
}

layoutSelect.addEventListener('change', () => runLayout(layoutSelect.value));
element.querySelector('.semantic-fit').addEventListener('click', () => cy && cy.fit(undefined, 45));
element.querySelector('.semantic-fullscreen').addEventListener('click', () => element.querySelector('.semantic-graph-shell').requestFullscreen());
watch('value', renderGraph);
renderGraph();
"""


_COLORS = ('#e8efff', '#e9f8f0', '#fff2dd', '#f2eafe', '#e7f8fa', '#fff0f3', '#eef2f6')
_BORDERS = ('#5270c6', '#3b9a69', '#cf842c', '#8756bd', '#3893a0', '#c85a73', '#778397')


def graph_payload(package, semantic=None) -> dict:
    if package is None:
        return {'schema_version': '3.0', 'scenario': '', 'nodes': [], 'edges': [],
                'evidence': {}, 'message': '������ɽṹ���ı�������'}
    document_type = package.metadata.document_category
    if document_type not in DOCUMENT_TYPES:
        document_type = '����'
    scenario = scenario_for_document_type(document_type)
    valid = (isinstance(semantic, dict) and semantic.get('schema_version') == '3.0'
             and semantic.get('document_id') == package.metadata.document_id)
    nodes = semantic.get('nodes', []) if valid else empty_graph_nodes(document_type)
    edges = semantic.get('edges', []) if valid else []
    categories = list(dict.fromkeys(node['category'] for node in nodes))
    category_style = {name: (_COLORS[index % len(_COLORS)], _BORDERS[index % len(_BORDERS)])
                      for index, name in enumerate(categories)}
    graph_nodes = []
    for node in nodes:
        values = node.get('values') or []
        preview = '��' if not values else '��'.join(str(item.get('value', '')) for item in values[:2])
        if len(preview) > 24:
            preview = preview[:23] + '��'
        color, border = category_style[node['category']]
        graph_nodes.append({
            'id': node['node_id'], 'name': node['name'], 'category': node['category'],
            'values': values, 'empty': not values, 'display_label': f"{node['name']}\n{preview}",
            'color': color, 'border_color': border,
        })
    name_by_id = {node['node_id']: node['name'] for node in nodes}
    graph_edges = []
    for index, edge in enumerate(edges):
        graph_edges.append({
            'id': f'edge-{index}', 'source': edge['source_node_id'], 'target': edge['target_node_id'],
            'source_name': name_by_id.get(edge['source_node_id'], edge['source_node_id']),
            'target_name': name_by_id.get(edge['target_node_id'], edge['target_node_id']),
            'relation_type': edge['relation_type'], 'record_id': edge.get('record_id'),
            'evidence_block_ids': edge.get('evidence_block_ids', []),
            'confidence': edge.get('confidence'),
        })
    evidence = {block.block_id: {'text': block.text, 'page_number': block.page_number,
                                 'block_type': block.block_type}
                for block in package.blocks}
    if valid:
        message = '����ڵ���ϵ�߲鿴���顣���ֶνڵ���ʾΪ���ޡ���'
    elif semantic:
        message = '��⵽�ɰ���������������ִ�������ȡ����3.0�ֶι�ϵͼ��'
    else:
        message = '��ǰչʾ������ȫ��ö���ֶΣ���������ȡ�����ɹ�ϵ�ߡ�'
    return {'schema_version': '3.0', 'document_id': package.metadata.document_id,
            'document_type': document_type, 'scenario': scenario, 'nodes': graph_nodes,
            'edges': graph_edges, 'evidence': evidence, 'message': message}

from gradio.events import Dependency

class SemanticGraph(gr.HTML):
    """Reusable field-node graph with local Cytoscape.js and evidence details."""

    def __init__(self, value=None, *, load_library=False, **kwargs):
        super().__init__(
            value=value or {'nodes': [], 'edges': [], 'evidence': {}, 'message': '����ͼ�ס�'},
            html_template=GRAPH_HTML,
            css_template=GRAPH_CSS,
            js_on_load=GRAPH_JS,
            head=_CYTOSCAPE_HEAD if load_library else None,
            apply_default_css=False,
            **kwargs,
        )

    def api_info(self):
        return {'type': 'object'}
    from typing import Callable, Literal, Sequence, Any, TYPE_CHECKING
    from gradio.blocks import Block
    if TYPE_CHECKING:
        from gradio.components import Timer
        from gradio.components.base import Component


def graph_json(payload: dict) -> str:
    """Small helper used by tests and diagnostics."""
    return json.dumps(payload, ensure_ascii=False)