"""Table/tree presentation for the unified business semantic extraction result."""
from __future__ import annotations

import gradio as gr

from document_and_text_data_resource_construction_system.semantic_graph import graph_payload


VIEW_HTML = """
<section class="semantic-view-shell">
  <div class="semantic-view-toolbar">
    <div>
      <strong>ͳһҵ��������</strong>
      <span class="semantic-view-status"></span>
    </div>
    <div class="semantic-view-tabs" role="tablist">
      <button type="button" class="semantic-view-tab is-active" data-view="table">������ͼ</button>
      <button type="button" class="semantic-view-tab" data-view="tree">������ͼ</button>
    </div>
  </div>
  <div class="semantic-view-content">
    <div class="semantic-view-main">
      <div class="semantic-table-panel"></div>
      <div class="semantic-tree-panel" hidden></div>
    </div>
    <aside class="semantic-view-detail">
      <h3>�ֶ�������ԭ��֤��</h3>
      <div class="semantic-detail-content">��������л����ڵ�鿴���顣</div>
    </aside>
  </div>
</section>
"""


VIEW_CSS = """
.semantic-view-shell { border: 1px solid #dce3ef; border-radius: 14px; overflow: hidden; background: #fff; }
.semantic-view-toolbar { display: flex; justify-content: space-between; gap: 18px; align-items: center;
  padding: 14px 16px; background: #f4f7ff; border-bottom: 1px solid #dce3ef; }
.semantic-view-toolbar strong { color: #22346f; font-size: 18px; }
.semantic-view-status { margin-left: 12px; color: #69758a; font-size: 13px; }
.semantic-view-tabs { display: flex; padding: 3px; border: 1px solid #cfd8e8; border-radius: 9px; background: #fff; }
.semantic-view-tab { padding: 7px 13px; border: 0; border-radius: 6px; background: transparent; color: #526078; cursor: pointer; }
.semantic-view-tab.is-active { color: #fff; background: #334f9d; }
.semantic-view-content { display: grid; grid-template-columns: minmax(0, 1fr) 330px; min-height: 560px; }
.semantic-view-main { min-width: 0; padding: 14px; overflow: auto; max-height: 680px; }
.semantic-view-detail { border-left: 1px solid #e1e6ef; padding: 17px; overflow: auto; max-height: 680px; }
.semantic-view-detail h3 { margin: 0 0 12px; color: #26375f; font-size: 16px; }
.semantic-result-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; }
.semantic-result-table th { position: sticky; top: 0; z-index: 1; padding: 10px; text-align: left;
  color: #405074; background: #eef3fb; border-bottom: 1px solid #ccd7e8; }
.semantic-result-table td { padding: 10px; vertical-align: top; border-bottom: 1px solid #e8edf4; color: #303b4e; }
.semantic-result-table tbody tr { cursor: pointer; }
.semantic-result-table tbody tr:hover { background: #f6f8fd; }
.semantic-result-table .empty { color: #8a94a5; }
.semantic-category-cell { color: #38518e; font-weight: 700; white-space: nowrap; }
.semantic-value-chip { display: inline-block; margin: 1px 5px 3px 0; padding: 3px 7px;
  border-radius: 999px; color: #314779; background: #edf2ff; }
.semantic-tree-root, .semantic-tree-category { margin: 6px 0; }
.semantic-tree-root > summary, .semantic-tree-category > summary { cursor: pointer; font-weight: 700; color: #263f7d; }
.semantic-tree-category { margin-left: 20px; padding: 7px 0; border-left: 2px solid #dbe4f4; }
.semantic-tree-category > summary { margin-left: 12px; }
.semantic-tree-fields { margin: 7px 0 0 24px; }
.semantic-tree-field { padding: 7px 10px; margin: 4px 0; border-radius: 7px; background: #f7f9fd; cursor: pointer; }
.semantic-tree-field:hover { background: #edf2fc; }
.semantic-tree-field b { color: #384967; }
.semantic-tree-field span { margin-left: 8px; color: #65728a; }
.semantic-detail-card { margin: 9px 0; padding: 10px 11px; border-left: 3px solid #5268b4;
  border-radius: 6px; background: #f6f8fd; overflow-wrap: anywhere; }
.semantic-detail-card small { display: block; margin-top: 5px; color: #778399; }
.semantic-evidence-card { margin: 9px 0; border: 1px solid #e1e6ef; border-radius: 8px; overflow: hidden; }
.semantic-evidence-card b { display: block; padding: 8px 10px; color: #405074; background: #f4f7fb; }
.semantic-evidence-card pre { margin: 0; padding: 11px; max-height: 220px; overflow: auto;
  white-space: pre-wrap; color: #303b4e; background: #fff; font-family: inherit; }
.semantic-empty-value { color: #8a94a5; font-weight: 700; }
@media(max-width: 900px) {
  .semantic-view-toolbar { align-items: flex-start; flex-direction: column; }
  .semantic-view-content { grid-template-columns: 1fr; }
  .semantic-view-detail { border-left: 0; border-top: 1px solid #e1e6ef; max-height: none; }
}
"""


VIEW_JS = r"""
const status = element.querySelector('.semantic-view-status');
const tablePanel = element.querySelector('.semantic-table-panel');
const treePanel = element.querySelector('.semantic-tree-panel');
const detail = element.querySelector('.semantic-detail-content');
const tabs = [...element.querySelectorAll('.semantic-view-tab')];

function textElement(tag, text, className='') {
  const item = document.createElement(tag);
  if (className) item.className = className;
  item.textContent = text;
  return item;
}

function valueText(values) {
  return (values || []).map(item => String(item.value)).join('��');
}

function showDetail(node, payload) {
  detail.replaceChildren();
  detail.append(textElement('b', node.name));
  detail.append(textElement('div', `�ֶ��飺${node.category}`, 'semantic-detail-card'));
  const values = node.values || [];
  if (!values.length) {
    detail.append(textElement('div', '��ǰ�ĵ�δ��ȡ�����ֶΡ�', 'semantic-empty-value'));
    return;
  }
  const evidenceIds = [];
  values.forEach(value => {
    const card = document.createElement('div');
    card.className = 'semantic-detail-card';
    card.append(textElement('div', String(value.value)));
    const confidence = Number.isFinite(value.confidence) ? `${Math.round(value.confidence * 100)}%` : 'δ�ṩ';
    card.append(textElement('small', `���Ŷȣ�${confidence}${value.record_id ? ` �� ��¼��${value.record_id}` : ''}`));
    detail.append(card);
    (value.evidence_block_ids || []).forEach(id => evidenceIds.push(id));
  });
  [...new Set(evidenceIds)].forEach(id => {
    const source = (payload.evidence || {})[id];
    const card = document.createElement('div');
    card.className = 'semantic-evidence-card';
    card.append(textElement('b', source ? `${id} �� �� ${source.page_number || '?'} ҳ` : id));
    card.append(textElement('pre', source ? source.text : '�޷���λ��ԭ��֤�ݡ�'));
    detail.append(card);
  });
}

function renderTable(payload, nodes) {
  tablePanel.replaceChildren();
  if (!nodes.length) {
    tablePanel.append(textElement('div', payload.message || '������������', 'semantic-empty-value'));
    return;
  }
  const table = document.createElement('table');
  table.className = 'semantic-result-table';
  const head = document.createElement('thead');
  const headerRow = document.createElement('tr');
  ['�ֶ���', 'ͳһ�ֶ�', '��ȡ���', '������Ŷ�', '֤����'].forEach(label => headerRow.append(textElement('th', label)));
  head.append(headerRow); table.append(head);
  const body = document.createElement('tbody');
  nodes.forEach(node => {
    const row = document.createElement('tr');
    row.append(textElement('td', node.category, 'semantic-category-cell'));
    row.append(textElement('td', node.name));
    const valueCell = document.createElement('td');
    const values = node.values || [];
    if (!values.length) valueCell.append(textElement('span', '��', 'empty'));
    values.forEach(item => valueCell.append(textElement('span', String(item.value), 'semantic-value-chip')));
    row.append(valueCell);
    const confidences = values.map(item => item.confidence).filter(Number.isFinite);
    row.append(textElement('td', confidences.length ? `${Math.round(Math.max(...confidences) * 100)}%` : '��'));
    const evidence = new Set(values.flatMap(item => item.evidence_block_ids || []));
    row.append(textElement('td', String(evidence.size)));
    row.addEventListener('click', () => showDetail(node, payload));
    body.append(row);
  });
  table.append(body); tablePanel.append(table);
}

function renderTree(payload, nodes) {
  treePanel.replaceChildren();
  if (!nodes.length) {
    treePanel.append(textElement('div', payload.message || '������������', 'semantic-empty-value'));
    return;
  }
  const groups = new Map();
  nodes.forEach(node => {
    if (!groups.has(node.category)) groups.set(node.category, []);
    groups.get(node.category).push(node);
  });
  const root = document.createElement('details');
  root.className = 'semantic-tree-root'; root.open = true;
  root.append(textElement('summary', `${payload.document_type || 'δȷ������'} �� ${payload.scenario || 'ͳһҵ������'}`));
  groups.forEach((items, category) => {
    const branch = document.createElement('details');
    branch.className = 'semantic-tree-category'; branch.open = true;
    const filled = items.filter(item => (item.values || []).length).length;
    branch.append(textElement('summary', `${category}���ѳ�ȡ ${filled}/${items.length}��`));
    const fields = document.createElement('div'); fields.className = 'semantic-tree-fields';
    items.forEach(node => {
      const item = document.createElement('div'); item.className = 'semantic-tree-field';
      item.append(textElement('b', node.name));
      item.append(textElement('span', valueText(node.values) || '��'));
      item.addEventListener('click', () => showDetail(node, payload));
      fields.append(item);
    });
    branch.append(fields); root.append(branch);
  });
  treePanel.append(root);
}

function render() {
  const payload = props.value || {};
  const nodes = payload.nodes || [];
  const filled = nodes.filter(node => (node.values || []).length).length;
  status.textContent = `${payload.document_type || 'δȷ������'} �� ${filled}/${nodes.length} ���ֶ��ѳ�ȡ`;
  detail.textContent = payload.message || '��������л����ڵ�鿴���顣';
  renderTable(payload, nodes);
  renderTree(payload, nodes);
}

tabs.forEach(tab => tab.addEventListener('click', () => {
  tabs.forEach(item => item.classList.toggle('is-active', item === tab));
  const showTree = tab.dataset.view === 'tree';
  tablePanel.hidden = showTree;
  treePanel.hidden = !showTree;
}));
watch('value', render);
render();
"""

from gradio.events import Dependency

class SemanticView(gr.HTML):
    """Vertical detail for one document and a wide table for batch summaries."""

    def __init__(self, value=None, **kwargs):
        super().__init__(value=value or semantic_view_payload(None), html_template=VIEW_HTML,
                        css_template=VIEW_CSS, js_on_load=VIEW_JS,
                        apply_default_css=False, **kwargs)

    def api_info(self):
        return {"type": "object"}
    from typing import Callable, Literal, Sequence, Any, TYPE_CHECKING
    from gradio.blocks import Block
    if TYPE_CHECKING:
        from gradio.components import Timer
        from gradio.components.base import Component


def semantic_view_payload(package, semantic=None):
    """Reuse the validated semantic projection while presenting it as table/tree data."""
    return graph_payload(package, semantic)