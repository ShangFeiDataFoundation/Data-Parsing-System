"""Master/detail semantic result views for one document or a whole batch."""
from __future__ import annotations

try:
    import gradio as gr
except ImportError:  # The FastAPI web app only needs the payload builders.
    gr = None

from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.semantic_graph import graph_payload
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes


def _columns():
    nodes = empty_graph_nodes(DOCUMENT_TYPES[0])
    return [{"field_code": node["node_id"], "field_name": node["name"],
             "category": node["category"]} for node in nodes]


UNIFIED_COLUMNS = _columns()


def _display_filename(filename):
    prefix = "__grdir__"
    name = str(filename)
    if not name.startswith(prefix):
        return name
    parts = name[len(prefix):].split("_", 2)
    if len(parts) == 3 and parts[0].isalnum() and parts[1].isdigit() and parts[2]:
        return parts[2]
    return name


def _document_row(package, semantic=None):
    projected = graph_payload(package, semantic)
    fields = {
        node["id"]: {
            "field_name": node["name"],
            "category": node["category"],
            "values": list(node.get("values") or []),
        }
        for node in projected.get("nodes", [])
    }
    fallback_values = {
        "文档名称": _display_filename(
            getattr(package.metadata, "filename", package.metadata.document_id)),
        "文档类型": package.metadata.document_category,
        "章节数": sum(block.block_type == "title" for block in package.blocks),
    }
    for column in UNIFIED_COLUMNS:
        if column["field_name"] not in fallback_values:
            continue
        field = fields.setdefault(column["field_code"], {
            "field_name": column["field_name"], "category": column["category"], "values": [],
        })
        if not field["values"]:
            field["values"] = [{"value": fallback_values[column["field_name"]],
                                "confidence": 1.0, "evidence_block_ids": [],
                                "source": "system_fallback"}]
        elif column["field_name"] == "文档名称":
            for value in field["values"]:
                value["value"] = _display_filename(value.get("value", ""))

    # summaries 也是大模型输出；统一“摘要”节点为空时，用批次摘要合并展示。
    summary_field = next((column for column in UNIFIED_COLUMNS if column["field_name"] == "摘要"), None)
    summaries = [str(value).strip() for value in (semantic or {}).get("summaries", []) if value]
    if summary_field and summaries and not fields.get(summary_field["field_code"], {}).get("values"):
        fields.setdefault(summary_field["field_code"], {
            "field_name": "摘要", "category": "内容概况", "values": [],
        })["values"] = [{"value": "\n".join(summaries), "confidence": None,
                          "evidence_block_ids": []}]

    valid = (isinstance(semantic, dict) and semantic.get("schema_version") == "3.0"
             and semantic.get("document_id") == package.metadata.document_id)
    return {
        "document_id": package.metadata.document_id,
        "document_name": _display_filename(
            getattr(package.metadata, "filename", package.metadata.document_id)),
        "document_type": package.metadata.document_category,
        "extraction_status": "complete" if valid and semantic.get("completion_status") == "complete"
        else "partial" if valid else "not_extracted",
        "fields": fields,
        "evidence": projected.get("evidence", {}),
    }


def semantic_view_payload(package, semantic=None):
    if package is None:
        return {"schema_version": "1.0", "view_mode": "detail",
                "columns": UNIFIED_COLUMNS, "documents": [],
                "message": "请先完成结构化文本解析。"}
    return {"schema_version": "1.0", "view_mode": "detail", "columns": UNIFIED_COLUMNS,
            "documents": [_document_row(package, semantic)],
            "message": "点击任意字段单元格可查看置信度和原文证据。"}


def semantic_batch_payload(records):
    """Build the upload-order wide table for every successfully parsed document."""
    documents = []
    for record in records or []:
        package = record.get("package") if isinstance(record, dict) else None
        if package is not None:
            documents.append(_document_row(package, package.semantic_json))
    return {"schema_version": "1.0", "view_mode": "summary", "columns": UNIFIED_COLUMNS,
            "documents": documents,
            "message": "每份上传文档占一行；点击字段单元格可查看置信度和原文证据。"}


VIEW_HTML = """
<section class="semantic-view-shell">
  <div class="semantic-view-toolbar">
    <div><strong class="semantic-view-title">当前文档业务语义</strong><span class="semantic-view-status"></span></div>
    <span class="semantic-view-hint">点击字段查看原文证据</span>
  </div>
  <div class="semantic-view-content">
    <div class="semantic-table-panel"></div>
    <aside class="semantic-view-detail">
      <h3>字段详情与原文证据</h3>
      <div class="semantic-detail-content">点击字段单元格查看详情。</div>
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
.semantic-view-hint { color: #69758a; font-size: 13px; }
.semantic-view-content { display: grid; grid-template-columns: minmax(0, 1fr) 330px; min-height: 520px; }
.semantic-table-panel { min-width: 0; overflow: auto; max-height: 680px; }
.semantic-view-detail { border-left: 1px solid #e1e6ef; padding: 17px; overflow: auto; max-height: 680px; }
.semantic-view-detail h3 { margin: 0 0 12px; color: #26375f; font-size: 16px; }
.semantic-result-table { min-width: max-content; border-collapse: separate; border-spacing: 0; font-size: 13px; }
.semantic-result-table th { position: sticky; top: 0; z-index: 2; min-width: 150px; max-width: 260px;
  padding: 10px; text-align: left; color: #405074; background: #eef3fb;
  border-right: 1px solid #d8e0ec; border-bottom: 1px solid #ccd7e8; white-space: nowrap; }
.semantic-result-table td { min-width: 150px; max-width: 260px; padding: 10px; vertical-align: top;
  border-right: 1px solid #edf0f5; border-bottom: 1px solid #e8edf4; color: #303b4e;
  white-space: normal; overflow-wrap: anywhere; cursor: pointer; }
.semantic-result-table tbody tr:hover td { background: #f8faff; }
.semantic-result-table th:first-child, .semantic-result-table td:first-child { position: sticky; left: 0;
  min-width: 230px; max-width: 300px; z-index: 3; background: #fff; font-weight: 700; color: #263f7d; }
.semantic-result-table th:first-child { z-index: 4; background: #e6edf9; }
.semantic-result-table .empty { color: #a0a8b5; }
.semantic-result-table .pending { color: #8a94a5; font-style: italic; }
.semantic-single-document { padding: 16px; }
.semantic-document-heading { margin-bottom: 15px; padding: 14px 16px; border-radius: 10px;
  background: #f4f7ff; color: #263f7d; }
.semantic-document-heading strong { display: block; margin-bottom: 5px; font-size: 17px; overflow-wrap: anywhere; }
.semantic-document-heading span { color: #69758a; font-size: 13px; }
.semantic-field-section { margin-bottom: 18px; border: 1px solid #e1e6ef; border-radius: 10px; overflow: hidden; }
.semantic-field-section h4 { margin: 0; padding: 10px 13px; color: #334878; background: #eef3fb; font-size: 15px; }
.semantic-field-row { width: 100%; display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: 12px;
  padding: 11px 13px; border: 0; border-top: 1px solid #edf0f5; background: #fff;
  color: #303b4e; font: inherit; text-align: left; cursor: pointer; }
.semantic-field-row:hover { background: #f8faff; }
.semantic-field-name { color: #52617a; font-weight: 700; }
.semantic-field-value { overflow-wrap: anywhere; }
.semantic-field-row.empty .semantic-field-value { color: #a0a8b5; }
.semantic-field-row.pending .semantic-field-value { color: #8a94a5; font-style: italic; }
.semantic-detail-card { margin: 9px 0; padding: 10px 11px; border-left: 3px solid #5268b4;
  border-radius: 6px; background: #f6f8fd; overflow-wrap: anywhere; }
.semantic-detail-card small { display: block; margin-top: 5px; color: #778399; }
.semantic-evidence-card { margin: 9px 0; border: 1px solid #e1e6ef; border-radius: 8px; overflow: hidden; }
.semantic-evidence-card b { display: block; padding: 8px 10px; color: #405074; background: #f4f7fb; }
.semantic-evidence-card pre { margin: 0; padding: 11px; max-height: 220px; overflow: auto;
  white-space: pre-wrap; color: #303b4e; background: #fff; font-family: inherit; }
.semantic-empty-value { padding: 22px; color: #8a94a5; font-weight: 700; }
@media(max-width: 900px) {
  .semantic-view-toolbar { align-items: flex-start; flex-direction: column; }
  .semantic-view-content { grid-template-columns: 1fr; }
  .semantic-view-detail { border-left: 0; border-top: 1px solid #e1e6ef; max-height: none; }
}
"""


VIEW_JS = r"""
const status = element.querySelector('.semantic-view-status');
const title = element.querySelector('.semantic-view-title');
const hint = element.querySelector('.semantic-view-hint');
const tablePanel = element.querySelector('.semantic-table-panel');
const detail = element.querySelector('.semantic-detail-content');

function textElement(tag, text, className='') {
  const item = document.createElement(tag);
  if (className) item.className = className;
  item.textContent = text;
  return item;
}

function showDetail(documentRow, column, field) {
  detail.replaceChildren();
  detail.append(textElement('b', `${documentRow.document_name} · ${column.field_name}`));
  detail.append(textElement('div', `字段组：${column.category}`, 'semantic-detail-card'));
  const values = field?.values || [];
  if (!values.length) {
    detail.append(textElement('div', documentRow.extraction_status === 'not_extracted'
      ? '该文档尚未执行大模型业务语义抽取。' : '大模型未从该文档中抽取到此字段。', 'semantic-empty-value'));
    return;
  }
  const evidenceIds = [];
  values.forEach(value => {
    const card = document.createElement('div'); card.className = 'semantic-detail-card';
    card.append(textElement('div', String(value.value)));
    const confidence = Number.isFinite(value.confidence) ? `${Math.round(value.confidence * 100)}%` : '未提供';
    card.append(textElement('small', `置信度：${confidence}${value.record_id ? ` · 记录：${value.record_id}` : ''}`));
    detail.append(card);
    (value.evidence_block_ids || []).forEach(id => evidenceIds.push(id));
  });
  [...new Set(evidenceIds)].forEach(id => {
    const source = (documentRow.evidence || {})[id];
    const card = document.createElement('div'); card.className = 'semantic-evidence-card';
    card.append(textElement('b', source ? `${id} · 第 ${source.page_number || '?'} 页` : id));
    card.append(textElement('pre', source ? source.text : '无法定位该原文证据。'));
    detail.append(card);
  });
}

function renderSingleDocument(documentRow, columns) {
  title.textContent = '当前文档业务语义';
  hint.textContent = '按字段组纵向查看，点击字段查看原文证据';
  status.textContent = `${columns.length} 个统一字段`;
  const shell = document.createElement('div'); shell.className = 'semantic-single-document';
  const heading = document.createElement('div'); heading.className = 'semantic-document-heading';
  heading.append(textElement('strong', documentRow.document_name));
  const stateText = documentRow.extraction_status === 'complete' ? '已完成'
    : documentRow.extraction_status === 'partial' ? '部分完成' : '待提取';
  heading.append(textElement('span', `${documentRow.document_type} · ${stateText}`));
  shell.append(heading);
  const categories = [];
  columns.forEach(column => {
    let category = categories.find(item => item.name === column.category);
    if (!category) { category = {name: column.category, columns: []}; categories.push(category); }
    category.columns.push(column);
  });
  categories.forEach(category => {
    const section = document.createElement('section'); section.className = 'semantic-field-section';
    section.append(textElement('h4', category.name));
    category.columns.forEach(column => {
      const field = documentRow.fields?.[column.field_code];
      const values = field?.values || [];
      const row = document.createElement('button'); row.type = 'button'; row.className = 'semantic-field-row';
      if (!values.length) row.classList.add(documentRow.extraction_status === 'not_extracted' ? 'pending' : 'empty');
      row.append(textElement('span', column.field_name, 'semantic-field-name'));
      row.append(textElement('span', values.map(item => String(item.value)).join('；') ||
        (documentRow.extraction_status === 'not_extracted' ? '待提取' : '—'), 'semantic-field-value'));
      row.addEventListener('click', () => showDetail(documentRow, column, field));
      section.append(row);
    });
    shell.append(section);
  });
  tablePanel.append(shell);
}

function renderBatchTable(documents, columns) {
  title.textContent = '文档业务语义汇总表';
  hint.textContent = '横向滚动查看全部统一字段';
  status.textContent = `${documents.length} 份文档 · ${columns.length} 个统一字段列`;
  const table = document.createElement('table'); table.className = 'semantic-result-table';
  const head = document.createElement('thead'); const headerRow = document.createElement('tr');
  columns.forEach(column => headerRow.append(textElement('th', column.field_name)));
  head.append(headerRow); table.append(head);
  const body = document.createElement('tbody');
  documents.forEach(documentRow => {
    const row = document.createElement('tr');
    columns.forEach(column => {
      const field = documentRow.fields?.[column.field_code];
      const values = field?.values || [];
      const cell = textElement('td', values.map(item => String(item.value)).join('；') ||
        (documentRow.extraction_status === 'not_extracted' ? '待提取' : '—'),
        values.length ? '' : documentRow.extraction_status === 'not_extracted' ? 'pending' : 'empty');
      cell.addEventListener('click', () => showDetail(documentRow, column, field));
      row.append(cell);
    });
    body.append(row);
  });
  table.append(body); tablePanel.append(table);
}

function render() {
  const payload = props.value || {};
  const columns = payload.columns || [];
  const documents = payload.documents || [];
  tablePanel.replaceChildren();
  detail.textContent = payload.message || '点击字段单元格查看详情。';
  if (!documents.length) {
    tablePanel.append(textElement('div', payload.message || '暂无文档。', 'semantic-empty-value'));
    return;
  }
  if (payload.view_mode === 'summary' || documents.length > 1) {
    renderBatchTable(documents, columns);
  } else {
    renderSingleDocument(documents[0], columns);
  }
}

watch('value', render);
render();
"""


if gr is not None:
    class SemanticView(gr.HTML):
        """Vertical detail for one document and a wide table for batch summaries."""

        def __init__(self, value=None, **kwargs):
            super().__init__(value=value or semantic_view_payload(None), html_template=VIEW_HTML,
                            css_template=VIEW_CSS, js_on_load=VIEW_JS,
                            apply_default_css=False, **kwargs)

        def api_info(self):
            return {"type": "object"}
else:
    class SemanticView:  # pragma: no cover - compatibility for optional Gradio installs
        def __init__(self, *args, **kwargs):
            raise RuntimeError("SemanticView requires Gradio; use the FastAPI web app instead.")
