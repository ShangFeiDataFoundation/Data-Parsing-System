"""Reusable Cytoscape.js projection for schema 3.0 semantic graphs."""
from __future__ import annotations

import json
from pathlib import Path

try:
    import gradio as gr
except ImportError:  # The FastAPI web app imports graph_payload without Gradio.
    gr = None

from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes, scenario_for_document_type


_CYTOSCAPE_PATH = Path(__file__).with_name('static') / 'cytoscape-3.33.1.min.js'
_CYTOSCAPE_HEAD = '<script>' + _CYTOSCAPE_PATH.read_text(encoding='utf-8') + '</script>'

GRAPH_HTML = """
<section class="semantic-graph-shell">
  <div class="semantic-graph-toolbar">
    <div><strong>字段关系图谱</strong><span class="semantic-graph-status"></span></div>
    <div class="semantic-graph-actions">
      <label>布局
        <select class="semantic-layout-select">
          <option value="cose">关系布局</option>
          <option value="circle">环形布局</option>
          <option value="grid">网格布局</option>
          <option value="breadthfirst">流程布局</option>
        </select>
      </label>
      <button type="button" class="semantic-fit">适应窗口</button>
      <button type="button" class="semantic-fullscreen">全屏</button>
    </div>
  </div>
  <div class="semantic-graph-workspace">
    <div class="semantic-graph-canvas" aria-label="业务语义字段关系图"></div>
    <aside class="semantic-graph-sidebar">
      <section>
        <h3>节点/边详情</h3>
        <div class="semantic-selection-detail">点击节点或关系边查看详情。</div>
      </section>
      <section>
        <h3>原文证据</h3>
        <div class="semantic-evidence-detail">选择节点或关系后显示对应原文。</div>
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
    evidenceDetail.append(textElement('span', '无原文证据。', 'semantic-empty-value'));
    return;
  }
  unique.forEach(id => {
    const block = (payload.evidence || {})[id];
    const card = document.createElement('div');
    card.className = 'semantic-evidence-card';
    card.append(textElement('b', block ? `${id} · 解析页码 ${block.page_number}` : id));
    card.append(textElement('pre', block ? block.text : '当前文档中无法定位该证据区块。'));
    evidenceDetail.append(card);
  });
}

function showNode(node, payload) {
  const data = node.data();
  selectionDetail.replaceChildren();
  selectionDetail.append(textElement('b', data.name));
  selectionDetail.append(textElement('div', `字段类别：${data.category}`, 'semantic-detail-meta'));
  const values = data.values || [];
  if (!values.length) {
    selectionDetail.append(textElement('div', '无', 'semantic-empty-value'));
    showEvidence([], payload);
    return;
  }
  const evidenceIds = [];
  values.forEach(value => {
    const item = document.createElement('div');
    item.className = 'semantic-detail-item';
    item.append(textElement('div', String(value.value)));
    const confidence = Number.isFinite(value.confidence) ? `${Math.round(value.confidence * 100)}%` : '未提供';
    const record = value.record_id ? ` · 记录 ${value.record_id}` : '';
    item.append(textElement('small', `置信度 ${confidence}${record}`));
    selectionDetail.append(item);
    (value.evidence_block_ids || []).forEach(id => evidenceIds.push(id));
  });
  showEvidence(evidenceIds, payload);
}

function showEdge(edge, payload) {
  const data = edge.data();
  selectionDetail.replaceChildren();
  const relationLabel = data.display_label || data.relation_type;
  const isTableRowRelation = data.relation_type === '同一记录';
  const title = isTableRowRelation
    ? `${data.source_name}与${data.target_name}的同行记录`
    : `${data.source_name} → ${relationLabel} → ${data.target_name}`;
  selectionDetail.append(textElement('b', title));
  const confidence = Number.isFinite(data.confidence) ? `${Math.round(data.confidence * 100)}%` : '未提供';
  const records = data.records || [];
  if (isTableRowRelation && records.length) {
    selectionDetail.append(textElement(
      'div', `以下字段值来自原文表格的同一数据行，共 ${records.length} 条对应记录。`,
      'semantic-detail-meta'
    ));
    records.forEach(record => {
      const item = document.createElement('div');
      item.className = 'semantic-detail-item';
      const sourceValues = (record.source_values || []).join('；') || '无';
      const targetValues = (record.target_values || []).join('；') || '无';
      item.append(textElement('div', `${data.source_name}：${sourceValues}`));
      item.append(textElement('div', `${data.target_name}：${targetValues}`));
      const itemConfidence = Number.isFinite(record.confidence)
        ? `${Math.round(record.confidence * 100)}%` : '未提供';
      const recordLocation = record.record_id || '未提供编号';
      item.append(textElement('small', `记录定位 ${recordLocation} · 置信度 ${itemConfidence}`));
      selectionDetail.append(item);
    });
  } else {
    selectionDetail.append(textElement('div', `置信度：${confidence}`, 'semantic-detail-meta'));
    if ((data.relation_count || 0) > 1) {
      selectionDetail.append(textElement(
        'div', `已合并 ${data.relation_count} 条相同字段关系，原文证据已去重汇总。`,
        'semantic-detail-meta'
      ));
    }
  }
  if (!isTableRowRelation && data.record_id) {
    selectionDetail.append(textElement('div', `关联记录：${data.record_id}`, 'semantic-detail-item'));
  }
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
  selectionDetail.textContent = payload.message || '点击节点或关系边查看详情。';
  evidenceDetail.textContent = '选择节点或关系后显示对应原文。';
  const nodes = (payload.nodes || []).map(node => ({data: node}));
  const edges = (payload.edges || []).map(edge => ({data: edge}));
  const initialLayout = edges.length ? 'cose' : 'grid';
  layoutSelect.value = initialLayout;
  const rawEdgeCount = Number.isFinite(payload.raw_edge_count) ? payload.raw_edge_count : edges.length;
  const aggregation = rawEdgeCount === edges.length ? '' : `（由 ${rawEdgeCount} 条原始关系聚合）`;
  status.textContent = `${payload.scenario || '未确定场景'} · ${nodes.length} 个字段节点 · ${edges.length} 条可视关系${aggregation}`;
  if (!window.cytoscape || !nodes.length) {
    canvas.append(textElement('div', payload.message || '暂无可展示的图谱，请先完成语义抽取。', 'semantic-empty-value'));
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
        'target-arrow-shape': 'triangle', 'arrow-scale': 0.8, 'label': 'data(display_label)',
        'font-family': 'Segoe UI, Microsoft YaHei, sans-serif', 'font-size': 10, 'color': '#53617a',
        'text-rotation': 'autorotate', 'text-background-color': '#ffffff', 'text-background-opacity': 0.9,
        'text-background-padding': 3
      }},
      {selector: 'edge[symmetric]', style: {'target-arrow-shape': 'none'}},
      {selector: ':selected', style: {'border-color': '#ff8a34', 'border-width': 4, 'line-color': '#ff8a34', 'target-arrow-color': '#ff8a34'}}
    ],
    layout: initialLayout === 'cose'
      ? {name: 'cose', animate: false, fit: true, padding: 45, nodeRepulsion: 850000, idealEdgeLength: 150}
      : {name: 'grid', animate: false, fit: true, padding: 45}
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


def _project_edges(edges: list[dict], nodes: list[dict]) -> list[dict]:
    """Collapse repeated visual edges without losing evidence or record details."""
    name_by_id = {node['node_id']: node['name'] for node in nodes}
    node_rank = {node['node_id']: index for index, node in enumerate(nodes)}
    values_by_record = {}
    for node in nodes:
        for value in node.get('values') or []:
            record_id = value.get('record_id')
            if record_id:
                values_by_record.setdefault((node['node_id'], record_id), []).append(
                    str(value.get('value', '')))
    projected = []
    same_record_groups = {}
    relation_groups = {}

    for index, edge in enumerate(edges):
        source = edge['source_node_id']
        target = edge['target_node_id']
        if edge['relation_type'] != '同一记录':
            key = (source, edge['relation_type'], target)
            group = relation_groups.get(key)
            if group is None:
                group = {
                    'id': f'relation-{len(relation_groups)}',
                    'source': source, 'target': target,
                    'source_name': name_by_id.get(source, source),
                    'target_name': name_by_id.get(target, target),
                    'relation_type': edge['relation_type'],
                    'symmetric': False, 'evidence_block_ids': [],
                    'confidence': None, 'relation_count': 0,
                    'record_ids': [], 'records': [],
                }
                relation_groups[key] = group
            group['relation_count'] += 1
            record_id = edge.get('record_id')
            if record_id and record_id not in group['record_ids']:
                group['record_ids'].append(record_id)
            group['evidence_block_ids'] = list(dict.fromkeys(
                group['evidence_block_ids'] + edge.get('evidence_block_ids', [])))
            confidences = [value for value in (group.get('confidence'), edge.get('confidence'))
                           if isinstance(value, (int, float))]
            group['confidence'] = max(confidences) if confidences else None
            continue

        ordered = sorted((source, target), key=lambda node_id: (node_rank.get(node_id, 10**9), node_id))
        pair = (ordered[0], ordered[1])
        group = same_record_groups.get(pair)
        if group is None:
            group = {
                'id': f'same-record-{len(same_record_groups)}',
                'source': pair[0], 'target': pair[1],
                'source_name': name_by_id.get(pair[0], pair[0]),
                'target_name': name_by_id.get(pair[1], pair[1]),
                'relation_type': '同一记录', 'symmetric': True,
                'records_by_key': {}, 'evidence_block_ids': [], 'confidence': None,
            }
            same_record_groups[pair] = group

        record_id = edge.get('record_id')
        record_key = record_id if record_id else f'__unidentified_edge_{index}'
        record = group['records_by_key'].get(record_key)
        if record is None:
            record = {'record_id': record_id, 'evidence_block_ids': [],
                      'confidence': edge.get('confidence')}
            group['records_by_key'][record_key] = record
        record['evidence_block_ids'] = list(dict.fromkeys(
            record['evidence_block_ids'] + edge.get('evidence_block_ids', [])))
        confidences = [value for value in (record.get('confidence'), edge.get('confidence'))
                       if isinstance(value, (int, float))]
        record['confidence'] = max(confidences) if confidences else None
        group['evidence_block_ids'] = list(dict.fromkeys(
            group['evidence_block_ids'] + edge.get('evidence_block_ids', [])))
        group_confidences = [value for value in (group.get('confidence'), edge.get('confidence'))
                             if isinstance(value, (int, float))]
        group['confidence'] = max(group_confidences) if group_confidences else None

    for group in relation_groups.values():
        count = group['relation_count']
        group['record_id'] = group['record_ids'][0] if len(group['record_ids']) == 1 else None
        group['display_label'] = (
            f"{group['relation_type']}（{count}条）" if count > 1 else group['relation_type']
        )
        projected.append(group)

    for group in same_record_groups.values():
        records = list(group.pop('records_by_key').values())
        for record in records:
            record_id = record.get('record_id')
            record['source_values'] = values_by_record.get((group['source'], record_id), [])
            record['target_values'] = values_by_record.get((group['target'], record_id), [])
        group['records'] = records
        group['record_count'] = len(records)
        group['record_id'] = None
        group['display_label'] = f'表格同行关联（{len(records)}条）'
        projected.append(group)
    return projected


def graph_payload(package, semantic=None) -> dict:
    if package is None:
        return {'schema_version': '3.0', 'scenario': '', 'nodes': [], 'edges': [],
                'evidence': {}, 'message': '请先完成结构化文本解析。'}
    document_type = package.metadata.document_category
    if document_type not in DOCUMENT_TYPES:
        return {'schema_version': '3.0', 'document_id': package.metadata.document_id,
                'document_type': document_type, 'scenario': '', 'nodes': [], 'edges': [],
                'evidence': {}, 'message': '文档类型尚未确定，请重新识别或手动指定固定类型。'}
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
        preview = '无' if not values else '；'.join(str(item.get('value', '')) for item in values[:2])
        if len(preview) > 24:
            preview = preview[:23] + '…'
        color, border = category_style[node['category']]
        graph_nodes.append({
            'id': node['node_id'], 'name': node['name'], 'category': node['category'],
            'values': values, 'empty': not values, 'display_label': f"{node['name']}\n{preview}",
            'color': color, 'border_color': border,
        })
    graph_edges = _project_edges(edges, nodes)
    evidence = {block.block_id: {'text': block.text, 'page_number': block.page_number,
                                 'block_type': block.block_type}
                for block in package.blocks}
    if valid:
        message = '点击节点或关系边查看详情。空字段节点显示为“无”。'
    elif semantic:
        message = '检测到旧版语义结果，请重新执行语义抽取生成3.0字段关系图。'
    else:
        message = '当前展示本场景全部枚举字段；完成语义抽取后生成关系边。'
    return {'schema_version': '3.0', 'document_id': package.metadata.document_id,
            'document_type': document_type, 'scenario': scenario, 'nodes': graph_nodes,
            'edges': graph_edges, 'raw_edge_count': len(edges),
            'evidence': evidence, 'message': message}


if gr is not None:
    class SemanticGraph(gr.HTML):
        """Reusable field-node graph with local Cytoscape.js and evidence details."""

        def __init__(self, value=None, *, load_library=False, **kwargs):
            super().__init__(
                value=value or {'nodes': [], 'edges': [], 'evidence': {}, 'message': '暂无图谱。'},
                html_template=GRAPH_HTML,
                css_template=GRAPH_CSS,
                js_on_load=GRAPH_JS,
                head=_CYTOSCAPE_HEAD if load_library else None,
                apply_default_css=False,
                **kwargs,
            )

        def api_info(self):
            return {'type': 'object'}
else:
    class SemanticGraph:  # pragma: no cover - compatibility for optional Gradio installs
        def __init__(self, *args, **kwargs):
            raise RuntimeError("SemanticGraph requires Gradio; use the FastAPI web app instead.")


def graph_json(payload: dict) -> str:
    """Small helper used by tests and diagnostics."""
    return json.dumps(payload, ensure_ascii=False)
