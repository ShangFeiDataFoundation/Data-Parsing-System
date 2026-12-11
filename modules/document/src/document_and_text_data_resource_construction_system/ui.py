from __future__ import annotations

import base64
import ctypes
from datetime import date
import json
import html
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from document_and_text_data_resource_construction_system.pipeline import PipelineOptions, TextResourcePipeline
from document_and_text_data_resource_construction_system.semantic import ModelOptions, extract_semantics, SemanticExtractionError
from document_and_text_data_resource_construction_system.classification import (
    DOCUMENT_TYPES,
    DocumentClassificationError,
    test_model_connection,
)
from document_and_text_data_resource_construction_system.history import DocumentHistory
from document_and_text_data_resource_construction_system.semantic_view import SemanticView, semantic_view_payload, semantic_batch_payload
from document_and_text_data_resource_construction_system.document_resource import write_document_resource

DEFAULT_API_BASE_URL = 'https://api.deepseek.com'
DEFAULT_MODEL_NAME = 'deepseek-flash'
MASKED_API_KEY = '****************'

FOLDER_DROP_JS = r"""
() => {
  const readDirectory = async (entry, parent = '') => {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      return [{file, path: `${parent}${entry.name}`}];
    }
    if (!entry.isDirectory) return [];
    const reader = entry.createReader();
    const children = [];
    while (true) {
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      children.push(...batch);
    }
    const nested = await Promise.all(children.map(
      (child) => readDirectory(child, `${parent}${entry.name}/`)
    ));
    return nested.flat();
  };
  const loadIntoUploader = (root, entries) => {
    const input = root.querySelector('input[type="file"]');
    if (!input || !entries.length) return;
    const transfer = new DataTransfer();
    const batchId = (crypto.randomUUID?.() || Math.random().toString(36).slice(2))
      .replaceAll('-', '').slice(0, 12);
    const pathMap = {};
    entries.sort((a, b) => a.path.localeCompare(b.path, 'zh-CN'))
           .forEach(({file, path}, index) => {
             const uploadedName = `__grdir__${batchId}_${index}_${file.name}`;
             pathMap[uploadedName] = (path || file.name).replaceAll('\\', '/');
             transfer.items.add(new File([file], uploadedName,
               {type: file.type, lastModified: file.lastModified}));
           });
    const manifestName = `__grdir_manifest__${batchId}.json`;
    transfer.items.add(new File(
      [JSON.stringify({version: 1, files: pathMap})], manifestName,
      {type: 'application/json'}
    ));
    input.dataset.folderDropReady = '1';
    input.files = transfer.files;
    input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const attach = () => {
    const root = document.getElementById('batch-file-input');
    if (!root || root.dataset.folderDropAttached) return;
    root.dataset.folderDropAttached = '1';
    root.addEventListener('change', (event) => {
      const input = event.target;
      if (!(input instanceof HTMLInputElement) || input.type !== 'file') return;
      if (input.dataset.folderDropReady === '1') {
        delete input.dataset.folderDropReady;
        return;
      }
      const files = Array.from(input.files || []);
      if (!files.some((file) => file.webkitRelativePath)) return;
      event.stopImmediatePropagation();
      loadIntoUploader(root, files.map((file) => ({
        file, path: file.webkitRelativePath || file.name
      })));
    }, true);
    root.addEventListener('drop', async (event) => {
      const items = Array.from(event.dataTransfer?.items || []);
      const entries = items.map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
      if (!entries.some((entry) => entry.isDirectory)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const files = (await Promise.all(entries.map((entry) => readDirectory(entry)))).flat();
      loadIntoUploader(root, files);
    }, true);
  };
  attach();
  new MutationObserver(attach).observe(document.body, {childList: true, subtree: true});
}
"""


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_ulong),
                ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def _protect_api_key(api_key: str) -> dict:
    """Protect a credential with the current Windows account when available."""
    if os.name != 'nt':
        return {'scheme': 'restricted-file', 'value': api_key}
    raw = api_key.encode('utf-8')
    buffer = ctypes.create_string_buffer(raw)
    source = _DataBlob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    protected = _DataBlob()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(source), None, None, None, None, 0x1,
            ctypes.byref(protected)):
        raise OSError('无法使用当前 Windows 用户保护 API 密钥。')
    try:
        value = ctypes.string_at(protected.pbData, protected.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(protected.pbData)
    return {'scheme': 'windows-dpapi', 'value': base64.b64encode(value).decode('ascii')}


def _unprotect_api_key(payload: dict) -> str:
    scheme = payload.get('scheme')
    value = payload.get('value', '')
    if scheme == 'restricted-file' and os.name != 'nt':
        return str(value)
    if scheme != 'windows-dpapi' or os.name != 'nt':
        return ''
    raw = base64.b64decode(value, validate=True)
    buffer = ctypes.create_string_buffer(raw)
    source = _DataBlob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    clear = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 0x1,
            ctypes.byref(clear)):
        return ''
    try:
        return ctypes.string_at(clear.pbData, clear.cbData).decode('utf-8')
    finally:
        ctypes.windll.kernel32.LocalFree(clear.pbData)


class RuntimeModelConfig:
    """Reuse one model credential for the current local calendar day."""

    def __init__(self, storage_path: Path | None = None, today_provider=None):
        self._lock = threading.RLock()
        self._storage_path = Path(storage_path) if storage_path else None
        self._today_provider = today_provider or date.today
        self._base_url = DEFAULT_API_BASE_URL
        self._model = DEFAULT_MODEL_NAME
        self._api_key = ''
        self._credential_date = None
        self._load_current_day()

    def _today(self):
        return self._today_provider().isoformat()

    def _clear(self, remove_file=False):
        self._base_url = DEFAULT_API_BASE_URL
        self._model = DEFAULT_MODEL_NAME
        self._api_key = ''
        self._credential_date = None
        if remove_file and self._storage_path:
            self._storage_path.unlink(missing_ok=True)

    def _load_current_day(self):
        if not self._storage_path or not self._storage_path.is_file():
            return
        try:
            payload = json.loads(self._storage_path.read_text(encoding='utf-8'))
            if payload.get('date') != self._today():
                self._clear(remove_file=True)
                return
            api_key = _unprotect_api_key(payload.get('api_key', {})).strip()
            if not api_key:
                self._clear(remove_file=True)
                return
            self._base_url = str(payload.get('base_url', '')).strip() or DEFAULT_API_BASE_URL
            self._model = str(payload.get('model', '')).strip() or DEFAULT_MODEL_NAME
            self._api_key = api_key
            self._credential_date = payload['date']
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            self._clear(remove_file=True)

    def _save_current_day(self):
        if not self._storage_path:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'version': 1,
            'date': self._credential_date,
            'base_url': self._base_url,
            'model': self._model,
            'api_key': _protect_api_key(self._api_key),
        }
        temporary = self._storage_path.with_suffix(self._storage_path.suffix + '.tmp')
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        if os.name != 'nt':
            temporary.chmod(0o600)
        temporary.replace(self._storage_path)

    def _expire_if_needed(self):
        if self._credential_date and self._credential_date != self._today():
            self._clear(remove_file=True)

    def is_configured(self):
        with self._lock:
            self._expire_if_needed()
            return bool(self._api_key)

    def settings(self):
        with self._lock:
            self._expire_if_needed()
            return self._base_url, self._model, bool(self._api_key)

    def api_key_for_today(self):
        with self._lock:
            self._expire_if_needed()
            return self._api_key

    def save_verified(self, base_url, model, api_key):
        with self._lock:
            self._base_url = (base_url or '').strip() or DEFAULT_API_BASE_URL
            self._model = (model or '').strip() or DEFAULT_MODEL_NAME
            self._api_key = (api_key or '').strip()
            if not self._api_key:
                raise ValueError('请填写 API 密钥。')
            self._credential_date = self._today()
            self._save_current_day()
            return self._base_url, self._model, self._api_key

    def resolve(self, base_url, model, api_key):
        with self._lock:
            self._expire_if_needed()
            supplied_key = (api_key or '').strip()
            if supplied_key == MASKED_API_KEY:
                supplied_key = ''
            if supplied_key:
                # Typed credentials can be used for the current action, but only
                # a successful connection test may persist them for the day.
                return (
                    (base_url or '').strip() or DEFAULT_API_BASE_URL,
                    (model or '').strip() or DEFAULT_MODEL_NAME,
                    supplied_key,
                )
            elif self._api_key:
                # Password fields are intentionally blank after refresh/restart.
                return self._base_url, self._model, self._api_key
            return (
                (base_url or '').strip() or DEFAULT_API_BASE_URL,
                (model or '').strip() or DEFAULT_MODEL_NAME,
                supplied_key,
            )

APP_CSS = """
.gradio-container, .gradio-container.dark {
  --body-background-fill: #ffffff; --body-text-color: #111827;
  --body-text-color-subdued: #738095; --block-background-fill: #ffffff;
  --block-border-color: #e2e7ef; --block-label-text-color: #273449;
  --block-title-text-color: #111827; --input-background-fill: #ffffff;
  --input-border-color: #dce2ec; --input-text-color: #111827;
  --background-fill-primary: #ffffff; --background-fill-secondary: #f5f7fb;
  --border-color-primary: #e2e7ef; --border-color-accent: #30418d;
  --button-primary-background-fill: #30418d;
  --button-primary-background-fill-hover: #243472;
  --button-primary-text-color: #ffffff;
  --button-secondary-background-fill: #f4f6fa;
  --button-secondary-background-fill-hover: #e9edf5;
  --button-secondary-text-color: #30418d;
  background: #fff !important; color: #111827 !important;
  width: 100% !important; max-width: 1440px !important; margin: auto; font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
body, gradio-app { background: #fff !important; }
#workflow-header { align-items: center; border-bottom: 1px solid #e2e7ef;
  padding: 18px 8px 24px; flex-wrap: nowrap !important; }
#workflow-brand { min-width: 240px; flex: 0 0 270px; }
.brand { display: flex; align-items: center; gap: 14px; font-size: 23px; font-weight: 700; color: #111827; }
.brand-mark { background: #30418d; color: white; border-radius: 7px; padding: 8px 17px; font-size: 28px; }
#workflow-nav { flex-wrap: nowrap !important; align-items: center; gap: 20px; overflow-x: auto; }
#model-settings-gear { flex: 0 0 48px !important; min-width: 48px !important; max-width: 48px;
  height: 48px; margin-left: auto; border-radius: 50%; font-size: 24px; padding: 0;
  color: #30418d; background: #eef1f7; border: 1px solid #dce2ec; }
#model-settings-gear:hover { background: #e1e6f2; }
#model-settings-modal { position: fixed !important; inset: 0; z-index: 9999;
  width: 100vw !important; max-width: none !important; height: 100vh;
  padding: 24px !important; background: #11182773; align-items: center; justify-content: center; }
#model-settings-dialog { width: min(560px, calc(100vw - 32px)); max-height: calc(100vh - 48px);
  overflow-y: auto; padding: 26px; border-radius: 14px; background: white;
  border: 1px solid #dce2ec; box-shadow: 0 24px 70px #11182740; }
#model-settings-dialog h2 { margin-top: 0; color: #111827; }
#model-settings-actions { justify-content: flex-end; }
#model-settings-close { max-width: 110px; }
#model-settings-test { max-width: 190px; }
#workflow-nav button { flex-shrink: 0; border: 0; border-radius: 40px; background: transparent;
  color: #738095; font-size: 18px; font-weight: 700; min-height: 58px; box-shadow: none; }
#workflow-nav button::before { display: inline-flex; align-items: center; justify-content: center;
  width: 32px; height: 32px; margin-right: 10px; border-radius: 50%; background: #eef1f7; color: #738095; }
#nav-upload::before { content: '1'; } #nav-parse::before { content: '2'; } #nav-semantic::before { content: '3'; }
#nav-visual::before { content: '4'; }
#workflow-nav { gap: 8px; }
#workflow-nav button { min-width: 170px !important; font-size: 16px; }
.visual-notice { padding: 16px; border-radius: 10px; background: #edf3ff; color: #30418d; }
.visual-partial, .visual-warning { background: #fff7e8; color: #895713; padding: 12px; border-radius: 8px; }
.visual-metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin: 20px 0; }
.visual-metric { padding: 18px; border: 1px solid #e2e7ef; border-radius: 12px; }
.visual-metric span { display: block; color: #738095; margin-bottom: 8px; }
.visual-metric strong { color: #111827; font-size: 21px; overflow-wrap: anywhere; }
.visual-meta { color: #738095; }
.visual-attributes { display: grid; grid-template-columns: 160px 1fr; gap: 10px; }
.visual-attributes dt { color: #738095; } .visual-attributes dd { margin: 0; overflow-wrap: anywhere; }
.visual-source { white-space: pre-wrap; max-height: 400px; overflow: auto; padding: 16px; background: #f5f7fb; }
@media(max-width: 650px) { .visual-metrics { grid-template-columns: 1fr; } }
#workflow-nav button.nav-active { background: #30418d; color: #fff; box-shadow: 0 4px 9px #30418d26; }
#workflow-nav button.nav-active::before { background: white; color: #30418d; }
#workflow-nav button:disabled { color: #cbd2df; opacity: 1; }
#workflow-nav button:disabled::before { color: #cbd2df; background: #f3f5f9; }
.workflow-page { padding: 30px 12px; }
#upload-welcome { text-align: center; padding: 22px 0 28px; }
#upload-welcome h1 { font-size: 36px; color: #111827; margin-bottom: 12px; }
#upload-welcome p { font-size: 19px; color: #738095; }
#upload-card { max-width: 820px; margin: 0 auto; padding: 28px;
  border: 1px solid #e2e7ef; border-radius: 14px; box-shadow: 0 5px 20px #22335b08; }
#parse-status, #semantic-status { border: 1px solid #e2e7ef;
  border-radius: 10px; padding: 18px; background: #f7f9fc; }
#parse-workspace, #semantic-workspace { align-items: stretch; gap: 18px; }
#semantic-heading { align-items: center; justify-content: flex-start; gap: 14px; }
#semantic-title { flex: 0 0 auto !important; min-width: 220px; }
#semantic-title h2 { margin: 0; }
#semantic-submit-all { flex: 0 0 auto !important; max-width: 260px; }
#semantic-submit-all button { min-height: 42px; }
#semantic-batch-status { margin: -4px 0 12px; color: #44516b; }
#document-list-panel, #document-detail-panel, #semantic-document-list-panel,
#semantic-result-panel { border: 1px solid #e2e7ef; border-radius: 14px;
  padding: 18px; background: #fff; }
#document-list-scroll, #semantic-document-list-scroll { max-height: 70vh; overflow-y: auto; gap: 8px; }
.document-list-button button { height: auto !important; min-height: 72px; text-align: left;
  white-space: pre-line; justify-content: flex-start; padding: 12px 14px; border: 1px solid #e2e7ef; }
.document-list-selected button { border: 2px solid #30418d !important; background: #eef2ff !important;
  color: #1f2f78 !important; box-shadow: 0 3px 10px #30418d18; }
.document-list-failed button { border-left: 4px solid #b42318; }
.document-list-processing button { border-left: 4px solid #2563eb; }
.document-list-skipped button { border-left: 4px solid #a16207; }
.document-list-complete button { border-left: 4px solid #16803b; }
.document-list-partial button { border-left: 4px solid #b26a00; }
.document-list-pending button { border-left: 4px solid #708198; }
.document-detail-card { margin-bottom: 14px; padding: 20px 22px; border-radius: 12px;
  background: #f5f7ff; border: 1px solid #dce3ff; }
.document-detail-card h3 { margin: 0 0 16px; overflow-wrap: anywhere; }
.document-detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.document-detail-grid div { padding: 11px; border-radius: 8px; background: #fff; }
.document-detail-grid span { display: block; color: #738095; font-size: 13px; margin-bottom: 4px; }
.document-detail-grid strong { color: #1f2f78; overflow-wrap: anywhere; }
.document-detail-card p { margin: 12px 0 0; color: #526176; }
.document-detail-error { background: #fff7ed; border-color: #fed7aa; }
#markdown-preview { max-height: 62vh; overflow: auto; padding: 18px; border: 1px solid #e2e7ef;
  border-radius: 10px; background: #fff; }
#markdown-source { max-height: 62vh; overflow: auto; }
@media(max-width: 850px) {
  #parse-workspace, #semantic-workspace { flex-direction: column; }
  #document-list-scroll, #semantic-document-list-scroll { max-height: 320px; }
  .document-detail-grid { grid-template-columns: 1fr; }
}
#history-section { margin: 36px auto 0; width: 100%; max-width: 1120px; }
.history-card { border: 1px solid #e0e6f0; border-radius: 12px; padding: 18px;
  align-items: center; background: white; margin-bottom: 10px; }
.history-info { display: flex; gap: 18px; align-items: center; min-width: 0; }
.history-icon { color: #4863eb; background: #f1f5ff; border-radius: 8px; padding: 14px; font-size: 28px; }
.history-name { color: #111827; font-size: 18px; font-weight: 700; overflow-wrap: anywhere; }
.history-badge { background: #f2f5fa; color: #63748c; font-size: 12px; padding: 3px 8px; border-radius: 5px; }
.history-time { color: #78859b; font-size: 14px; margin-top: 7px; }
.history-action { flex: 0 0 85px !important; min-width: 85px !important; }
#history-pagination { justify-content: center; align-items: center; margin-top: 16px; }
#history-pagination button { flex: 0 0 110px !important; min-width: 110px !important; }
#history-page-status { flex: 0 0 160px !important; min-width: 160px !important; text-align: center; }
@media (max-width: 850px) {
  #workflow-header { flex-direction: column; align-items: stretch; }
  #workflow-brand { min-width: 0; } #workflow-nav { gap: 6px; }
  #workflow-nav button { font-size: 14px; min-width: 170px !important; }
  #upload-welcome h1 { font-size: 28px; } #upload-card { padding: 16px; }
}
"""


def build_theme():
    import gradio as gr

    theme = gr.themes.Default(primary_hue=gr.themes.colors.indigo,
                              font=['Segoe UI', 'Microsoft YaHei', 'sans-serif'])
    values = theme.to_dict()['theme']
    # Use the same light palette even when the browser prefers dark mode.
    return theme.set(**{key: values[key[:-5]] for key in values
                        if key.endswith('_dark') and key[:-5] in values})


def history_page_number(count, page, delta=0):
    total = max(1, (count + 4) // 5)
    current = min(max(int(page or 1), 1), total)
    return min(max(current + delta, 1), total), total

ENGINE_CHOICES = [
    ("自动分流（MarkItDown＋扫描件 OCR，推荐）", "auto"),
    ("MarkItDown（快速转 Markdown）", "markitdown"),
    ("快速解析（逐页文本层＋轻量 OCR）", "fast"),
    ("PP-StructureV3（图片/PDF 版面识别）", "pp-structurev3"),
    ("原生轻量解析", "native"),
]

CATEGORY_CHOICES = [
    ("大模型自动识别（推荐）", "auto"),
    *((document_type, document_type) for document_type in DOCUMENT_TYPES),
]

BUSINESS_STAGE_CHOICES = [
    ("未指定", "unspecified"),
    ("设计", "design"),
    ("制造", "manufacturing"),
    ("试验", "test"),
    ("运行", "operation"),
    ("维修", "maintenance"),
]

ENTITY_TYPE_LABELS = {
    "request_number": "申请编号",
    "submission_date": "提交日期",
    "requested_by": "申请人",
    "department": "部门",
    "aircraft_model": "飞机型号",
    "registration_number": "飞机注册号",
    "location": "地点",
    "priority": "优先级",
    "issue": "问题描述",
    "required_action": "要求措施",
    "assigned_technician": "维修人员",
    "target_completion_date": "计划完成日期",
    "approval_status": "审批状态",
    "component": "相关部件",
}

ISSUE_CODE_LABELS = {
    "NO_CONTENT": "未解析到内容",
    "MISSING_REQUEST_NUMBER": "缺少申请编号",
    "MISSING_AIRCRAFT_MODEL": "缺少飞机型号",
    "MISSING_ISSUE": "缺少问题描述",
    "MISSING_REQUIRED_ACTION": "缺少要求措施",
    "MISSING_EVIDENCE": "缺少原文证据",
    "LOW_CONFIDENCE": "置信度较低",
}

SEVERITY_LABELS = {"critical": "严重", "warning": "警告", "info": "提示"}
REVIEW_STATUS_LABELS = {
    "auto_approved": "自动通过",
    "pending_review": "等待人工复核",
    "rejected": "不通过",
}
PARSER_LABELS = {
    "PP-StructureV3": "PP-StructureV3 文档结构解析",
    "native-text-parser": "原生文本解析",
    "native-docx-parser": "原生 DOCX 解析",
    "native-pdf-parser": "原生 PDF 文本层解析",
    "fast-document-parser": "智能快速解析",
    "markitdown": "Microsoft MarkItDown 快速转换",
}


def semantic_export_file(source_path, run_dir, document_name, partial=False):
    """Create a document-named download copy without changing the internal artifact name."""
    source = Path(source_path)
    name = str(document_name or '文档')
    if name.startswith('__grdir__'):
        parts = name[len('__grdir__'):].split('_', 2)
        if len(parts) == 3 and parts[2]:
            name = parts[2]
    stem = Path(name).stem.strip() or '文档'
    safe_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', stem).strip(' .') or '文档'
    suffix = '_业务语义_部分结果.json' if partial else '_业务语义.json'
    export_dir = Path(run_dir) / 'downloads'
    export_dir.mkdir(parents=True, exist_ok=True)
    target = export_dir / f'{safe_stem[:120]}{suffix}'
    shutil.copy2(source, target)
    return str(target)


def build_app(project_root: Path):
    import gradio as gr

    pipeline = TextResourcePipeline(project_root)
    history = DocumentHistory(project_root)
    runtime_model_config = RuntimeModelConfig(
        project_root / 'data' / '.runtime' / 'daily-model-config.json'
    )

    def model_settings_values(show_dialog):
        base_url, model, configured = runtime_model_config.settings()
        status = (
            '✅ 今日 API 已配置并通过连接测试。密钥已安全保存，不会在输入框中回显。'
            if configured else
            '⚠️ 今日尚未配置 API。请填写下方信息并完成连接测试。'
        )
        displayed_key = MASKED_API_KEY if configured else ''
        return (base_url, model, displayed_key, status,
                gr.update(visible=show_dialog or not configured))

    def load_model_settings():
        return model_settings_values(False)

    def open_model_settings():
        return model_settings_values(True)

    def close_model_settings():
        return gr.update(visible=False)

    def prompt_for_missing_settings():
        if runtime_model_config.is_configured():
            return gr.skip()
        return gr.update(visible=True)

    def verify_and_save_model_settings(base_url, model, api_key):
        entered_key = (api_key or '').strip()
        candidate_key = (
            runtime_model_config.api_key_for_today()
            if entered_key in {'', MASKED_API_KEY} else entered_key
        )
        try:
            message = test_model_connection(base_url, model, candidate_key)
            runtime_model_config.save_verified(base_url, model, candidate_key)
            return f'✅ {message} 已保存为今日共用配置。', MASKED_API_KEY
        except (ValueError, DocumentClassificationError) as exc:
            return f'❌ 连接失败：{str(exc).rstrip("。")}。配置未保存。', api_key

    def classification_card(package):
        classification = package.processing_info.get('classification', {})
        confidence = classification.get('confidence')
        confidence_text = (
            f'{confidence * 100:.0f}%' if isinstance(confidence, (int, float)) else '未提供'
        )
        document_type = classification.get('document_type') or package.metadata.document_category
        reason = classification.get('reason')
        reason_html = f'<p>判断依据：{html.escape(str(reason))}</p>' if reason else ''
        file_type = Path(package.metadata.filename).suffix.lstrip('.').upper() or '未知'
        type_state = '类型识别待完成' if classification.get('source') == 'unavailable' else '类型识别完成'
        return (
            '<div class="document-detail-card">'
            f'<h3>{html.escape(package.metadata.filename)}</h3>'
            '<div class="document-detail-grid">'
            f'<div><span>文件格式</span><strong>{html.escape(file_type)}</strong></div>'
            f'<div><span>业务类型</span><strong>{html.escape(str(document_type))}</strong></div>'
            f'<div><span>处理状态</span><strong>结构解析成功</strong></div>'
            f'<div><span>类型状态</span><strong>{type_state}</strong></div>'
            '</div>'
            f'<p>分类置信度：{confidence_text}</p>{reason_html}'
            '</div>'
        )

    def package_status(package):
        hidden_warnings = {
            'DOCX 保留文档顺序、标题和表格；页码未经过排版计算，以区块编号定位。'
        }
        warning_text = "\n".join(
            f"- {item}" for item in package.processing_warnings if item not in hidden_warnings
        )
        parser_label = PARSER_LABELS.get(
            package.metadata.parser_name, package.metadata.parser_name
        )
        status = (
            f"解析器：{parser_label} {package.metadata.parser_version}\n\n"
            + f"区块：{len(package.blocks)}"
            + f"\n\n解析耗时：{package.processing_info['parse_seconds']:.2f} 秒　"
            + f"缓存：{'命中' if package.processing_info['cache_hit'] else '未命中'}"
        )
        if warning_text:
            status += f"\n\n处理提示：\n{warning_text}"
        return status

    def package_document_values(package, run_dir):
        semantic = package.semantic_json
        is_current = isinstance(semantic, dict) and semantic.get('schema_version') == '3.0'
        semantic_name = ('semantic.partial.json'
                         if is_current and semantic.get('completion_status') == 'partial'
                         else 'semantic.json')
        semantic_path = Path(run_dir) / semantic_name
        final_name = ('document-resource.partial.json'
                      if is_current and semantic.get('completion_status') == 'partial'
                      else 'document-resource.json')
        final_path = Path(run_dir) / final_name
        if is_current and not final_path.is_file():
            try:
                final_path = write_document_resource(
                    package, semantic, Path(run_dir), final_name
                )
            except (OSError, ValueError, TypeError):
                final_path = Path(run_dir) / final_name
        downloadable = str(final_path) if is_current and final_path.is_file() else None
        semantic_downloadable = (
            str(semantic_path) if is_current and semantic_path.is_file() else None
        )
        current_graph = semantic_view_payload(package, semantic)
        if is_current:
            completion = semantic.get('completion_status')
            semantic_status = (
                '该文档业务语义已提取完成，内容仍需业务复核。'
                if completion == 'complete'
                else '该文档当前为部分语义结果，可再次执行继续处理。'
            )
        else:
            semantic_status = '可选择启用大模型语义抽取。'
        return (
            package_status(package),
            classification_card(package),
            package.markdown,
            (package, str(run_dir)),
            json.dumps(semantic, ensure_ascii=False, indent=2) if is_current else '{}',
            downloadable, [semantic_downloadable] if semantic_downloadable else None,
            semantic_status,
            gr.update(interactive=bool(package.blocks)),
            current_graph, current_graph,
        )

    def semantic_record_status(record):
        if record.get('status') != 'success' or record.get('package') is None:
            return '不可提取', 'failed'
        explicit = record.get('semantic_status')
        if explicit == 'processing':
            return '正在提取', 'processing'
        if explicit == 'failed':
            return '提取失败', 'failed'
        semantic = record['package'].semantic_json
        if isinstance(semantic, dict) and semantic.get('schema_version') == '3.0':
            if semantic.get('completion_status') == 'complete':
                return '已完成', 'complete'
            return '部分完成', 'partial'
        return '待提取', 'pending'

    def set_record_semantic_status(batch_state_value, package, status, error=''):
        for record in (batch_state_value or {}).get('items', []):
            if record.get('package') is package:
                record['semantic_status'] = status
                record['semantic_error'] = error
                break

    def unavailable_document_values(record):
        empty_graph = semantic_view_payload(None)
        status_labels = {'failed': '解析失败', 'skipped': '已跳过'}
        status_label = status_labels.get(record.get('status'), '无法查看')
        detail = (
            '<div class="document-detail-card document-detail-error">'
            f'<h3>{html.escape(record.get("filename", "未知文档"))}</h3>'
            '<div class="document-detail-grid">'
            f'<div><span>文件格式</span><strong>{html.escape(record.get("file_type", "未知"))}</strong></div>'
            f'<div><span>处理状态</span><strong>{status_label}</strong></div>'
            '</div>'
            f'<p>{html.escape(record.get("error") or "没有可用的结构化文本。")}</p>'
            '</div>'
        )
        return (f'{status_label}：{record.get("error") or "没有可用结果。"}', detail, '', None,
                '{}', None, None, '当前文档不能进入语义抽取。',
                gr.update(interactive=False), empty_graph, empty_graph)

    def refresh_history():
        try:
            return history.list()
        except (OSError, ValueError, TypeError):
            raise gr.Error('历史列表读取失败，请检查本地历史索引文件。')

    def restore_history(run_id):
        try:
            package, run_dir = history.load(run_id)
        except (OSError, ValueError, TypeError, KeyError):
            raise gr.Error('历史结果不存在或已损坏，请刷新列表或重新上传解析。')
        semantic = package.semantic_json
        current_graph = semantic_view_payload(package, semantic)
        is_current = isinstance(semantic, dict) and semantic.get('schema_version') == '3.0'
        semantic_path = run_dir / (
            'semantic.partial.json'
            if is_current and semantic.get('completion_status') == 'partial'
            else 'semantic.json'
        )
        final_path = run_dir / 'document-resource.json'
        if is_current and not final_path.is_file():
            try:
                final_path = write_document_resource(package, semantic, run_dir)
            except (OSError, ValueError, TypeError):
                final_path = run_dir / 'document-resource.json'
        downloadable_path = str(final_path) if is_current and final_path.is_file() else None
        semantic_downloadable_path = (
            str(semantic_path) if is_current and semantic_path.is_file() else None
        )
        values = (f'已恢复历史解析结果：{package.metadata.filename}\n\n'
                  f'区块：{len(package.blocks)}　无需重复解析。',
                  classification_card(package), package.markdown, (package, str(run_dir)),
                  json.dumps(semantic, ensure_ascii=False, indent=2) if semantic else '{}',
                  downloadable_path,
                  [semantic_downloadable_path] if semantic_downloadable_path else None,
                  ('已恢复文档业务语义汇总表，内容仍需业务复核。' if is_current else
                   '检测到旧版语义结果，请重新提取业务语义生成统一字段结果。' if semantic else
                   '可选择启用大模型语义抽取。'),
                  current_graph, current_graph)
        navigation = list(page_updates(1))
        navigation[-2]['interactive'] = bool(package.blocks)
        cleared_batch = ({'items': []}, None, package.markdown)
        return values + tuple(navigation[:6]) + cleared_batch + tuple(navigation[6:])

    def request_remove(run_id):
        path = history.run_path(run_id)
        data = json.loads((path / 'resource.json').read_text(encoding='utf-8'))
        return run_id, gr.update(visible=True), f'确认移除“{data["metadata"]["filename"]}”的历史记录？原始文档、解析结果和缓存不会删除。'

    def confirm_remove(run_id):
        if not run_id:
            raise gr.Error('请先选择要移除的记录。')
        try:
            history.hide(run_id)
        except (OSError, ValueError, TypeError):
            raise gr.Error('移除失败，原始文件未删除。请刷新后重试。')
        return refresh_history(), None, gr.update(visible=False)

    def cancel_remove():
        return None, gr.update(visible=False)

    def process_documents(
        uploaded_files,
        engine,
        category,
        business_stage,
        force_reparse,
        api_base_url,
        api_model,
        api_key,
        progress=gr.Progress(),
    ):
        if not uploaded_files:
            empty_graph = semantic_view_payload(None)
            document_values = ("请先上传文件。", "", "", None, '{}', None, None,
                               '等待结构解析。', gr.update(interactive=False),
                               empty_graph, empty_graph)
            return document_values + ({'items': []}, None, '')
        try:
            resolved_base_url, resolved_model, resolved_api_key = runtime_model_config.resolve(
                api_base_url, api_model, api_key
            )
            result = pipeline.process_batch(
                uploaded_files,
                PipelineOptions(
                    engine=engine,
                    document_category=category,
                    business_stage=business_stage,
                    source_system='页面上传',
                    force_reparse=force_reparse,
                    classification_base_url=resolved_base_url,
                    classification_model=resolved_model,
                    classification_api_key=resolved_api_key,
                ),
                progress=progress,
            )
            records = []
            for item in result.items:
                document_type = '—'
                if item.package is not None:
                    classification = item.package.processing_info.get('classification', {})
                    document_type = (
                        classification.get('document_type')
                        or item.package.metadata.document_category
                    )
                records.append({
                    'filename': Path(item.relative_path).name,
                    'file_type': item.file_type,
                    'document_type': document_type,
                    'status': item.status,
                    'error': item.error,
                    'package': item.package,
                    'run_dir': str(item.run_dir) if item.run_dir else None,
                    'semantic_status': (
                        'complete'
                        if item.package is not None
                        and isinstance(item.package.semantic_json, dict)
                        and item.package.semantic_json.get('schema_version') == '3.0'
                        and item.package.semantic_json.get('completion_status') == 'complete'
                        else 'partial'
                        if item.package is not None
                        and isinstance(item.package.semantic_json, dict)
                        and item.package.semantic_json.get('schema_version') == '3.0'
                        else 'pending'
                    ),
                    'semantic_error': '',
                })
            selected_index = next(
                (index for index, record in enumerate(records) if record['status'] == 'success'),
                0 if records else None,
            )
            batch_state_value = {'items': records}
            if selected_index is not None and records[selected_index]['status'] == 'success':
                first = records[selected_index]
                document_values = package_document_values(first['package'], first['run_dir'])
                markdown_source_value = first['package'].markdown
            elif selected_index is not None:
                document_values = unavailable_document_values(records[selected_index])
                markdown_source_value = ''
            else:
                empty_graph = semantic_view_payload(None)
                document_values = (
                    f"批量处理完成，但没有可查看的成功结果。失败 {len(result.failed)} 个，"
                    f"跳过 {len(result.skipped)} 个。",
                    '', '', None, '{}', None, None, '结构解析未产生成功结果。',
                    gr.update(interactive=False), empty_graph, empty_graph,
                )
                markdown_source_value = ''
            aggregate_view = semantic_batch_payload(records)
            # The semantic page is a master/detail view of the selected document;
            # only the final visualization page keeps the whole-batch table.
            document_values = document_values[:-1] + (aggregate_view,)
            return document_values + (batch_state_value, selected_index, markdown_source_value)
        except Exception as exc:
            empty_graph = semantic_view_payload(None)
            document_values = (
                f"批量处理失败：{type(exc).__name__}: {exc}", "", "", None, '{}', None,
                None, '结构解析失败。', gr.update(interactive=False), empty_graph, empty_graph,
            )
            return document_values + ({'items': []}, None, '')

    def select_batch_document(batch_state_value, selected_index):
        items = (batch_state_value or {}).get('items', [])
        try:
            record = items[int(selected_index)]
        except (TypeError, ValueError, IndexError):
            empty_graph = semantic_view_payload(None)
            document_values = ('请选择一个文档。', '', '', None, '{}', None, None,
                               '等待选择文档。', gr.update(interactive=False),
                               empty_graph, empty_graph)
            return (None,) + document_values + ('',)
        if record.get('status') != 'success' or record.get('package') is None:
            document_values = unavailable_document_values(record)
            markdown_source_value = ''
        else:
            document_values = package_document_values(record['package'], record['run_dir'])
            markdown_source_value = record['package'].markdown
        aggregate_view = semantic_batch_payload(items)
        document_values = document_values[:-1] + (aggregate_view,)
        return (int(selected_index),) + document_values + (markdown_source_value,)

    def process_semantics(state, base_url, model, api_key, batch_state_value=None,
                          progress=gr.Progress(), request_semaphore=None):
        if not state:
            empty_graph = semantic_view_payload(None)
            return '请先完成结构解析。', '{}', None, None, empty_graph, empty_graph
        package, run_path = state
        try:
            base_url, model, api_key = runtime_model_config.resolve(base_url, model, api_key)
            if not api_key:
                raise ValueError('请先在“文档上传”的统一大模型设置中填写 API 密钥。')
            resource_path = Path(run_path) / 'resource.json'
            source_resource = json.loads(resource_path.read_text(encoding='utf-8'))
            # A user click on the extraction button initiates the API request.
            result = extract_semantics(
                package,
                ModelOptions(base_url, model, api_key, True),
                progress,
                checkpoint_dir=Path(run_path) / 'semantic_batches',
                source_resource=source_resource,
                request_semaphore=request_semaphore,
            )
            text = json.dumps(result, ensure_ascii=False, indent=2)
            path = Path(run_path) / 'semantic.json'
            path.write_text(text, encoding='utf-8')
            package.semantic_json = result
            set_record_semantic_status(batch_state_value, package, 'complete')
            pipeline._save(package, Path(run_path))
            final_path = write_document_resource(package, result, Path(run_path))
            current_graph = semantic_view_payload(package, result)
            batch_graph = semantic_batch_payload((batch_state_value or {}).get('items', []))
            if not batch_graph['documents']:
                batch_graph = current_graph
            return ('关键数据增强 JSON 已生成；每项关键原文后均附带对应的语义增强结果，内容仍需业务复核。',
                    text, str(final_path), [str(path)], current_graph, batch_graph)
        except SemanticExtractionError as exc:
            if exc.partial_result is not None:
                previous = package.semantic_json
                previous_complete = (
                    isinstance(previous, dict)
                    and previous.get('schema_version') == '3.0'
                    and previous.get('completion_status') == 'complete'
                )
                # Keep an earlier complete result authoritative. Otherwise retain
                # the partial result in memory so document switching can restore it.
                if not previous_complete:
                    package.semantic_json = exc.partial_result
                set_record_semantic_status(batch_state_value, package, 'partial', str(exc))
                partial_graph = semantic_view_payload(package, exc.partial_result)
                semantic_partial_path = exc.partial_path
                try:
                    final_partial_path = str(write_document_resource(
                        package, exc.partial_result, Path(run_path), 'document-resource.partial.json'
                    ))
                except (OSError, ValueError, TypeError):
                    final_partial_path = None
                return (f'语义抽取未全部完成：{str(exc).rstrip("。.")}。以下为部分结果；原有完整结果未覆盖。',
                        json.dumps(exc.partial_result, ensure_ascii=False, indent=2),
                        final_partial_path,
                        [semantic_partial_path] if semantic_partial_path else None,
                        partial_graph, partial_graph)
            previous = package.semantic_json
            set_record_semantic_status(batch_state_value, package, 'failed', str(exc))
            previous_graph = semantic_view_payload(package, previous)
            batch_graph = semantic_batch_payload((batch_state_value or {}).get('items', []))
            if not batch_graph['documents']:
                batch_graph = previous_graph
            previous_is_current = isinstance(previous, dict) and previous.get('schema_version') == '3.0'
            previous_file = Path(run_path) / 'document-resource.json'
            if previous_is_current and not previous_file.is_file():
                try:
                    previous_file = write_document_resource(package, previous, Path(run_path))
                except (OSError, ValueError, TypeError):
                    pass
            previous_path = str(previous_file) if previous_is_current and previous_file.is_file() else None
            previous_semantic_file = Path(run_path) / 'semantic.json'
            previous_semantic_path = (
                str(previous_semantic_file)
                if previous_is_current and previous_semantic_file.is_file() else None
            )
            return (f'语义抽取失败：{str(exc).rstrip("。.")}。结构化文本及上次成功结果仍保留。',
                    json.dumps(previous, ensure_ascii=False, indent=2) if previous else '{}',
                    previous_path,
                    [previous_semantic_path] if previous_semantic_path else None,
                    previous_graph, batch_graph)
        except Exception as exc:
            # Provider response bodies and credentials must never appear in the UI/logs.
            message = str(exc).rstrip('。.') if isinstance(exc, (ValueError, RuntimeError)) else '模型处理异常，请检查 API 配置'
            previous = package.semantic_json
            set_record_semantic_status(batch_state_value, package, 'failed', message)
            previous_graph = semantic_view_payload(package, previous)
            batch_graph = semantic_batch_payload((batch_state_value or {}).get('items', []))
            if not batch_graph['documents']:
                batch_graph = previous_graph
            previous_is_current = isinstance(previous, dict) and previous.get('schema_version') == '3.0'
            previous_file = Path(run_path) / 'document-resource.json'
            if previous_is_current and not previous_file.is_file():
                try:
                    previous_file = write_document_resource(package, previous, Path(run_path))
                except (OSError, ValueError, TypeError):
                    pass
            previous_path = str(previous_file) if previous_is_current and previous_file.is_file() else None
            previous_semantic_file = Path(run_path) / 'semantic.json'
            previous_semantic_path = (
                str(previous_semantic_file)
                if previous_is_current and previous_semantic_file.is_file() else None
            )
            return (f'语义抽取失败：{message}。结构化文本及上次成功结果仍保留。',
                    json.dumps(previous, ensure_ascii=False, indent=2) if previous else '{}',
                    previous_path,
                    [previous_semantic_path] if previous_semantic_path else None,
                    previous_graph, batch_graph)

    def process_all_semantics(batch_state_value, selected_index, base_url, model, api_key,
                              progress=gr.Progress()):
        items = (batch_state_value or {}).get('items', [])
        available = [
            (index, record) for index, record in enumerate(items)
            if record.get('status') == 'success'
            and record.get('package') is not None
            and record.get('run_dir')
        ]

        revision = 0

        def current_delivery(message):
            nonlocal revision
            revision += 1
            semantic_files = []
            for _, record in available:
                semantic = record['package'].semantic_json
                if not isinstance(semantic, dict) or semantic.get('schema_version') != '3.0':
                    continue
                filename = ('semantic.partial.json'
                            if semantic.get('completion_status') == 'partial'
                            else 'semantic.json')
                path = Path(record['run_dir']) / filename
                if path.is_file():
                    semantic_files.append(str(path))
            # A fresh state snapshot makes the rendered document list update for
            # every completed document while the remaining workers keep running.
            snapshot = {
                'items': [dict(record) for record in items],
                'semantic_revision': revision,
            }
            return (
                message,
                snapshot,
                semantic_batch_payload(items),
                semantic_files or None,
            )

        if not available:
            yield current_delivery('没有可进行业务语义提取的文档。')
            return

        base_url, model, api_key = runtime_model_config.resolve(
            base_url, model, api_key
        )
        if not api_key:
            yield current_delivery('请先在模型设置中填写并保存 API 密钥。')
            return

        pending = []
        skipped = 0
        for index, record in available:
            semantic = record['package'].semantic_json
            complete = (
                isinstance(semantic, dict)
                and semantic.get('schema_version') == '3.0'
                and semantic.get('completion_status') == 'complete'
            )
            if complete:
                record['semantic_status'] = 'complete'
                record['semantic_error'] = ''
                skipped += 1
            else:
                record['semantic_status'] = 'processing'
                record['semantic_error'] = ''
                pending.append((index, record))

        succeeded = partial = failed = 0
        # Document workers and all of their internal fragment workers share the
        # same semaphore, so folder extraction never exceeds four API requests.
        request_semaphore = threading.BoundedSemaphore(4)

        yield current_delivery(
            f'批量提取已开始：正在提取 {len(pending)} 篇，已完成跳过 {skipped} 篇。'
        )

        def run_one(index, record):
            output = process_semantics(
                (record['package'], record['run_dir']),
                base_url,
                model,
                api_key,
                batch_state_value=None,
                progress=None,
                request_semaphore=request_semaphore,
            )
            semantic = record['package'].semantic_json
            if (isinstance(semantic, dict)
                    and semantic.get('schema_version') == '3.0'
                    and semantic.get('completion_status') == 'complete'):
                status = 'complete'
            elif (isinstance(semantic, dict)
                  and semantic.get('schema_version') == '3.0'
                  and semantic.get('completion_status') == 'partial'):
                status = 'partial'
            else:
                status = 'failed'
            return index, record, status, output[0]

        if pending:
            if progress:
                progress(0, desc=f'准备并发提取 {len(pending)} 篇文档')
            with ThreadPoolExecutor(
                    max_workers=min(4, len(pending)),
                    thread_name_prefix='semantic-document') as executor:
                futures = {
                    executor.submit(run_one, index, record): (index, record)
                    for index, record in pending
                }
                for completed, future in enumerate(as_completed(futures), start=1):
                    fallback_index, fallback_record = futures[future]
                    try:
                        index, record, status, message = future.result()
                    except Exception as exc:
                        index, record, status = fallback_index, fallback_record, 'failed'
                        message = f'未预期错误：{type(exc).__name__}'
                    record['semantic_status'] = status
                    record['semantic_error'] = '' if status == 'complete' else message
                    if status == 'complete':
                        succeeded += 1
                    elif status == 'partial':
                        partial += 1
                    else:
                        failed += 1
                    if progress:
                        progress(
                            completed / len(pending),
                            desc=f'已完成 {completed}/{len(pending)}：{record.get("filename", "文档")}',
                        )
                    remaining = len(pending) - completed
                    yield current_delivery(
                        f'批量提取进行中：已处理 {completed}/{len(pending)} 篇，'
                        f'成功 {succeeded} 篇，部分完成 {partial} 篇，失败 {failed} 篇，'
                        f'仍在提取 {remaining} 篇。'
                    )

        summary = (
            f'一键提取完成：本轮成功 {succeeded} 篇，部分完成 {partial} 篇，'
            f'失败 {failed} 篇，已完成跳过 {skipped} 篇。'
        )
        yield current_delivery(summary)

    def refresh_batch_semantic_state(batch_state_value):
        value = batch_state_value or {'items': []}
        return {
            **value,
            'items': [dict(record) for record in value.get('items', [])],
            'semantic_revision': int(value.get('semantic_revision', 0)) + 1,
        }

    def page_updates(active):
        return tuple(gr.update(visible=index == active) for index in range(4)) + tuple(
            gr.update(elem_classes=['nav-active'] if index == active else []) for index in range(4)
        )

    def show_visual(state, text, batch_state_value=None):
        semantic = None
        final_json = {}
        try:
            semantic = json.loads(text or '{}')
        except (ValueError, TypeError):
            pass
        if state:
            filename = (
                'document-resource.partial.json'
                if isinstance(semantic, dict) and semantic.get('completion_status') == 'partial'
                else 'document-resource.json'
            )
            final_path = Path(state[1]) / filename
            try:
                final_json = json.loads(final_path.read_text(encoding='utf-8'))
            except (OSError, ValueError, TypeError):
                final_json = {}
        graph = semantic_batch_payload((batch_state_value or {}).get('items', []))
        if not graph['documents']:
            graph = semantic_view_payload(state[0], semantic) if state else semantic_view_payload(None)
            graph['view_mode'] = 'summary'

        semantic_files = []
        for record in (batch_state_value or {}).get('items', []):
            package = record.get('package') if isinstance(record, dict) else None
            run_dir = record.get('run_dir') if isinstance(record, dict) else None
            result = getattr(package, 'semantic_json', None) if package is not None else None
            if not run_dir or not isinstance(result, dict) or result.get('schema_version') != '3.0':
                continue
            filename = ('semantic.partial.json'
                        if result.get('completion_status') == 'partial'
                        else 'semantic.json')
            candidate = Path(run_dir) / filename
            if candidate.is_file():
                try:
                    semantic_files.append(semantic_export_file(
                        candidate,
                        run_dir,
                        record.get('filename') or getattr(
                            package.metadata, 'filename', package.metadata.document_id
                        ),
                        result.get('completion_status') == 'partial',
                    ))
                except OSError:
                    semantic_files.append(str(candidate))
        if not semantic_files and state and isinstance(semantic, dict):
            filename = ('semantic.partial.json'
                        if semantic.get('completion_status') == 'partial'
                        else 'semantic.json')
            candidate = Path(state[1]) / filename
            if semantic.get('schema_version') == '3.0' and candidate.is_file():
                try:
                    semantic_files.append(semantic_export_file(
                        candidate,
                        state[1],
                        getattr(state[0].metadata, 'filename', state[0].metadata.document_id),
                        semantic.get('completion_status') == 'partial',
                    ))
                except OSError:
                    semantic_files.append(str(candidate))
        semantic_files = list(dict.fromkeys(semantic_files))
        return page_updates(3) + (graph, final_json, semantic_files or None)

    def show_upload():
        return page_updates(0)

    def show_parse():
        return page_updates(1)

    def show_semantic(state):
        if not state or not state[0].blocks:
            raise gr.Error('请先完成结构化文本解析，再进入业务语义抽取。')
        return page_updates(2)

    def update_semantic_next(state):
        return gr.update(interactive=bool(state and state[0].blocks))

    def reset_document():
        empty_graph = semantic_view_payload(None)
        document_values = ('文件列表已变更，请开始解析。', '', '', None, '{}', None, None,
                           '请先完成结构解析。', gr.update(interactive=False),
                           empty_graph, empty_graph)
        return document_values + ({'items': []}, None, '')

    def begin_parse(uploaded_files):
        if not uploaded_files:
            raise gr.Error('请先上传文档或文件夹。')
        values = list(reset_document())
        values[0] = '正在按路径顺序解析文档，请稍候……'
        navigation = list(page_updates(1))
        navigation[-2]['interactive'] = False
        document_values = tuple(values[:8] + values[9:11])
        batch_values = tuple(values[11:])
        return document_values + tuple(navigation[:6]) + batch_values + tuple(navigation[6:])

    with gr.Blocks(title="文档与文本数据资源构建系统") as app:
        resource_state = gr.State(None)
        batch_state = gr.State({'items': []})
        batch_selected_state = gr.State(None)
        history_state = gr.State([])
        pending_remove = gr.State(None)
        with gr.Row(elem_id='workflow-header'):
            gr.HTML('<div class="brand"><span class="brand-mark">D</span><span>文档与文本数据资源构建系统</span></div>', elem_id='workflow-brand')
            with gr.Row(elem_id='workflow-nav'):
                nav_upload = gr.Button('文档上传', elem_id='nav-upload', elem_classes=['nav-active'], min_width=180)
                nav_parse = gr.Button('结构化文本解析', elem_id='nav-parse', min_width=230)
                nav_semantic = gr.Button('业务语义抽取', elem_id='nav-semantic', interactive=False, min_width=210)
                nav_visual = gr.Button('可视化展示', elem_id='nav-visual', min_width=170)
            settings_gear = gr.Button('⚙', elem_id='model-settings-gear',
                                      elem_classes=['model-settings-gear'])
        with gr.Column(
            visible=not runtime_model_config.is_configured(),
            elem_id='model-settings-modal',
        ) as settings_modal:
            with gr.Column(elem_id='model-settings-dialog'):
                gr.Markdown('## 大模型设置\n四个页面共用当天通过连接测试的配置。')
                model_config_status = gr.Markdown(elem_id='model-config-status')
                api_base_url = gr.Textbox(
                    label='API 基础地址（或完整 /chat/completions 地址）',
                    value=runtime_model_config.settings()[0],
                )
                api_model = gr.Textbox(
                    label='模型名称', value=runtime_model_config.settings()[1]
                )
                api_key = gr.Textbox(
                    label='API 密钥（已配置时可留空）', type='password', value=''
                )
                with gr.Row(elem_id='model-settings-actions'):
                    settings_close = gr.Button('关闭', elem_id='model-settings-close')
                    settings_test = gr.Button(
                        '测试连接并保存', variant='primary', elem_id='model-settings-test'
                    )
        settings_timer = gr.Timer(value=60, active=True)
        with gr.Column(visible=True, elem_id='upload-page', elem_classes=['workflow-page']) as upload_page:
            gr.Markdown('# 欢迎使用文档与文本数据资源构建系统\n拖入文件夹或选择多个文档，批量完成结构化解析', elem_id='upload-welcome')
            with gr.Column(elem_id='upload-card'):
                file_input = gr.File(
                    label='文档或文件夹（支持递归读取）', type='filepath', file_count='directory',
                    elem_id='batch-file-input',
                )
                gr.Markdown('支持 PDF、图片、DOCX、TXT、Markdown、CSV、JSON 和 HTML；其他类型会在结果中标记为“已跳过”。')
                engine = gr.Dropdown(ENGINE_CHOICES, value='auto', label='解析引擎',
                                     info='正常文本页原生提取，扫描/乱码页轻量 OCR；复杂版面可手动选择精细解析。')
                category = gr.Dropdown(
                    CATEGORY_CHOICES,
                    value='auto',
                    label='文档类型',
                    info='自动识别时由大模型从固定文种枚举中选择；手动选择时不调用分类模型。',
                )
                business_stage = gr.Dropdown(BUSINESS_STAGE_CHOICES, value='unspecified', label='业务阶段')
                force_reparse = gr.Checkbox(label='忽略缓存，强制重新解析', value=False)
                submit = gr.Button('开始批量解析', variant='primary')
            with gr.Column(elem_id='history-section'):
                with gr.Row():
                    gr.Markdown('## ◷ 历史文档（本地上传）')
                    history_refresh = gr.Button('刷新列表', size='sm', scale=0)
                gr.Markdown('解析完成的文档保存在本机，点击“查看”恢复结果。每页显示 5 条。')
                history_page = gr.State(1)
                with gr.Column(visible=False) as remove_panel:
                    remove_message = gr.Markdown()
                    with gr.Row():
                        remove_confirm = gr.Button('确认移除记录', variant='primary')
                        remove_cancel = gr.Button('取消')
                history_cards = gr.Column()
        with gr.Column(visible=False, elem_id='parse-page', elem_classes=['workflow-page']) as parse_page:
            gr.Markdown('## 结构化文本解析')
            with gr.Row(elem_id='parse-workspace'):
                with gr.Column(scale=1, min_width=280, elem_id='document-list-panel'):
                    gr.Markdown('### 文档列表')
                    document_list = gr.Column(elem_id='document-list-scroll')
                with gr.Column(scale=3, min_width=480, elem_id='document-detail-panel'):
                    status = gr.Markdown('请在“文档上传”中选择文件并开始解析。', elem_id='parse-status')
                    classification_result = gr.HTML('', elem_id='classification-result')
                    with gr.Tabs():
                        with gr.Tab('Markdown 预览'):
                            markdown_output = gr.Markdown('', elem_id='markdown-preview')
                        with gr.Tab('Markdown 源码'):
                            markdown_source = gr.Code(
                                '', language='markdown', lines=28, max_lines=60,
                                interactive=False, elem_id='markdown-source',
                            )
                    semantic_next = gr.Button('下一步：业务语义抽取 →', variant='primary',
                                              interactive=False, elem_id='semantic-next')

        with gr.Column(visible=False, elem_id='semantic-page', elem_classes=['workflow-page']) as semantic_page:
            with gr.Row(elem_id='semantic-heading'):
                gr.Markdown('## 业务语义抽取', elem_id='semantic-title', min_width=220)
                model_submit_all = gr.Button(
                    '一键提取全部文档业务语义', variant='primary',
                    elem_id='semantic-submit-all', scale=0, min_width=240,
                )
            batch_status = gr.Markdown('', elem_id='semantic-batch-status')
            with gr.Row(elem_id='semantic-workspace'):
                with gr.Column(scale=1, min_width=280, elem_id='semantic-document-list-panel'):
                    gr.Markdown('### 文档列表')
                    semantic_document_list = gr.Column(elem_id='semantic-document-list-scroll')
                with gr.Column(scale=3, min_width=520, elem_id='semantic-result-panel'):
                    model_status = gr.Markdown('等待结构解析。', elem_id='semantic-status')
                    model_submit = gr.Button(
                        '提取当前文档业务语义', variant='secondary',
                        elem_id='semantic-submit',
                    )
                    semantic_graph = SemanticView(semantic_view_payload(None),
                                                  elem_id='semantic-graph-primary')
                    semantic_file = gr.File(label='下载当前文档关键数据增强 JSON')
                    visual_next = gr.Button('查看可视化结果 →', variant='primary')

        with gr.Column(visible=False, elem_id='visual-page', elem_classes=['workflow-page']) as visual_page:
            gr.Markdown('## 可视化展示\n集中查看一份文档一行的业务语义汇总表，并下载第三阶段业务语义 JSON。')
            visual_graph = SemanticView(semantic_view_payload(None), elem_id='semantic-graph-visual')
            gr.Markdown('## 第三阶段结果文件')
            visual_file = gr.File(
                label='下载第三阶段业务语义 JSON（每份文档一个）',
                file_count='multiple',
            )
            with gr.Accordion('查看最终关键数据增强 JSON', open=False):
                visual_json = gr.JSON(label='最终关键数据增强 JSON')
            semantic_output = gr.State('{}')

        document_outputs = [status, classification_result, markdown_output, resource_state,
                            semantic_output, semantic_file, visual_file, model_status, nav_semantic,
                            semantic_graph, visual_graph]
        batch_outputs = [batch_state, batch_selected_state, markdown_source]
        all_parse_outputs = document_outputs + batch_outputs
        navigation_outputs = [upload_page, parse_page, semantic_page, visual_page, nav_upload, nav_parse, nav_semantic, nav_visual]
        nav_visual.click(show_visual, inputs=[resource_state, semantic_output, batch_state],
                         outputs=navigation_outputs + [visual_graph, visual_json, visual_file])
        visual_next.click(show_visual, inputs=[resource_state, semantic_output, batch_state],
                          outputs=navigation_outputs + [visual_graph, visual_json, visual_file],
                          js='(...args) => { window.scrollTo(0, 0); return args; }')

        with document_list:
            @gr.render(inputs=[batch_state, batch_selected_state])
            def render_document_list(batch, selected_index):
                records = (batch or {}).get('items', [])
                if not records:
                    gr.Markdown('暂无文档。完成批量解析后，可在这里点击切换。')
                    return
                success_count = sum(record.get('status') == 'success' for record in records)
                gr.Markdown(f'共 {len(records)} 个文档 · {success_count} 个解析成功')
                status_labels = {'success': '成功', 'failed': '失败', 'skipped': '已跳过'}
                for index, record in enumerate(records):
                    status_name = status_labels.get(record.get('status'), '未知')
                    label = (
                        f'{record.get("filename", "未知文档")}\n'
                        f'{record.get("file_type", "未知")} · '
                        f'{record.get("document_type", "—")} · {status_name}'
                    )
                    classes = ['document-list-button', f'document-list-{record.get("status", "unknown")}']
                    if selected_index == index:
                        classes.append('document-list-selected')
                    select_document = gr.Button(
                        label, elem_classes=classes, key=f'document-{index}-{record.get("filename", "")}'
                    )
                    select_document.click(
                        lambda current_batch, item_index=index: select_batch_document(
                            current_batch, item_index
                        ),
                        inputs=[batch_state],
                        outputs=[batch_selected_state] + document_outputs + [markdown_source],
                        concurrency_limit=1,
                        concurrency_id='document-workflow',
                    )

        with semantic_document_list:
            @gr.render(inputs=[batch_state, batch_selected_state])
            def render_semantic_document_list(batch, selected_index):
                records = (batch or {}).get('items', [])
                if not records:
                    gr.Markdown('暂无文档。请先完成结构化文本解析。')
                    return
                available = sum(record.get('status') == 'success' for record in records)
                gr.Markdown(f'共 {len(records)} 个文档 · {available} 个可提取')
                for index, record in enumerate(records):
                    semantic_status, semantic_class = semantic_record_status(record)
                    label = (
                        f'{record.get("filename", "未知文档")}\n'
                        f'{record.get("document_type", "—")} · {semantic_status}'
                    )
                    classes = ['document-list-button', f'document-list-{semantic_class}']
                    if selected_index == index:
                        classes.append('document-list-selected')
                    select_document = gr.Button(
                        label, elem_classes=classes,
                        key=f'semantic-document-{index}-{record.get("filename", "")}',
                        interactive=semantic_class != 'processing',
                    )
                    select_document.click(
                        lambda current_batch, item_index=index: select_batch_document(
                            current_batch, item_index
                        ),
                        inputs=[batch_state],
                        outputs=[batch_selected_state] + document_outputs + [markdown_source],
                        concurrency_limit=1,
                        concurrency_id='semantic-selection',
                    )

        with history_cards:
            @gr.render(inputs=[history_state, history_page])
            def render_history(records, page):
                if not records:
                    gr.Markdown('暂无历史文档，上传并解析后会自动显示在这里。')
                current, total_pages = history_page_number(len(records), page)
                for record in records[(current - 1) * 5:current * 5]:
                    with gr.Row(elem_classes=['history-card'], key=record['id']):
                        gr.HTML('<div class="history-info"><span class="history-icon">▤</span><div>'
                                f'<div class="history-name">{html.escape(record["filename"])} '
                                '<span class="history-badge">本地</span></div>'
                                f'<div class="history-time">{html.escape(record["time"])} · '
                                f'{html.escape(record["status"])}</div></div></div>', scale=5)
                        remove = gr.Button('移除', size='sm', elem_classes=['history-action'])
                        open_record = gr.Button('查看 ›', size='sm', elem_classes=['history-action'])
                        open_record.click(lambda run_id=record['id']: restore_history(run_id),
                                          outputs=(document_outputs[:8] + document_outputs[9:]
                                                   + navigation_outputs[:6] + batch_outputs
                                                   + navigation_outputs[6:]),
                                          concurrency_limit=1, concurrency_id='document-workflow')
                        remove.click(lambda run_id=record['id']: request_remove(run_id),
                                     outputs=[pending_remove, remove_panel, remove_message])
                with gr.Row(elem_id='history-pagination', key='history-pagination-row'):
                    previous_page = gr.Button('上一页', size='sm', interactive=current > 1, key='history-previous')
                    gr.Markdown(f'第 {current} / {total_pages} 页 · 共 {len(records)} 条', elem_id='history-page-status', key='history-page-label', preserved_by_key=[])
                    next_page = gr.Button('下一页', size='sm', interactive=current < total_pages, key='history-next')
                previous_page.click(lambda count=len(records), page=current: history_page_number(count, page, -1)[0],
                                    outputs=[history_page])
                next_page.click(lambda count=len(records), page=current: history_page_number(count, page, 1)[0],
                                outputs=[history_page])

        app.load(refresh_history, outputs=[history_state], js=FOLDER_DROP_JS)
        app.load(
            load_model_settings,
            outputs=[api_base_url, api_model, api_key, model_config_status, settings_modal],
        )
        settings_gear.click(
            open_model_settings,
            outputs=[api_base_url, api_model, api_key, model_config_status, settings_modal],
        )
        settings_close.click(close_model_settings, outputs=[settings_modal])
        settings_test.click(
            verify_and_save_model_settings,
            inputs=[api_base_url, api_model, api_key],
            outputs=[model_config_status, api_key],
            concurrency_limit=1,
            concurrency_id='model-settings',
        )
        settings_timer.tick(prompt_for_missing_settings, outputs=[settings_modal])
        history_refresh.click(refresh_history, outputs=[history_state])
        remove_confirm.click(confirm_remove, inputs=[pending_remove],
                             outputs=[history_state, pending_remove, remove_panel],
                             concurrency_limit=1, concurrency_id='document-workflow')
        remove_cancel.click(cancel_remove, outputs=[pending_remove, remove_panel])
        submit.click(
            begin_parse, inputs=[file_input],
            outputs=(document_outputs[:8] + document_outputs[9:]
                     + navigation_outputs[:6] + batch_outputs + navigation_outputs[6:]),
            concurrency_limit=1, concurrency_id='document-workflow',
        ).success(
            fn=process_documents,
            inputs=[file_input, engine, category, business_stage, force_reparse,
                    api_base_url, api_model, api_key],
            outputs=all_parse_outputs,
            concurrency_limit=1,
            concurrency_id='document-workflow',
        ).then(refresh_history, outputs=[history_state])
        model_submit.click(
            process_semantics,
            inputs=[resource_state, api_base_url, api_model, api_key, batch_state],
            outputs=[model_status, semantic_output, semantic_file, visual_file,
                     semantic_graph, visual_graph],
            concurrency_limit=1,
            concurrency_id='semantic-extraction',
        ).then(
            refresh_batch_semantic_state,
            inputs=[batch_state],
            outputs=[batch_state],
        ).then(refresh_history, outputs=[history_state])
        model_submit_all.click(
            process_all_semantics,
            inputs=[batch_state, batch_selected_state, api_base_url, api_model, api_key],
            outputs=[batch_status, batch_state, visual_graph, visual_file],
            concurrency_limit=1,
            concurrency_id='semantic-extraction',
        ).then(refresh_history, outputs=[history_state])
        nav_upload.click(show_upload, outputs=navigation_outputs)
        nav_parse.click(show_parse, outputs=navigation_outputs)
        nav_semantic.click(show_semantic, inputs=[resource_state], outputs=navigation_outputs)
        semantic_next.click(show_semantic, inputs=[resource_state], outputs=navigation_outputs,
                            js='(...args) => { window.scrollTo(0, 0); return args; }')
        resource_state.change(update_semantic_next, inputs=[resource_state], outputs=[semantic_next])
        file_input.change(reset_document, outputs=all_parse_outputs,
                          concurrency_limit=1, concurrency_id='document-workflow')
    return app
