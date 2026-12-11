"""Local run history. Removing a record only hides it, never deletes artifacts."""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from document_and_text_data_resource_construction_system.models import (BoundingBox, DocumentBlock, DocumentMetadata,
                                       Entity, Evidence, QualityIssue, Relation, ResourcePackage)


class DocumentHistory:
    def __init__(self, project_root: Path):
        self.root = (project_root / 'data' / 'runs').resolve()
        self.hidden_path = project_root / 'data' / 'history-hidden.json'
        self.lock = threading.RLock()

    def _hidden(self):
        if not self.hidden_path.exists():
            return set()
        return set(json.loads(self.hidden_path.read_text(encoding='utf-8')))

    def run_path(self, run_id):
        if not isinstance(run_id, str) or not run_id or '/' in run_id or '\\' in run_id:
            raise ValueError('无效历史记录。')
        path = (self.root / run_id).resolve()
        if path.parent != self.root or not path.is_dir():
            raise ValueError('历史记录不存在。')
        return path

    def list(self):
        with self.lock:
            hidden = self._hidden()
            records = []
            for path in sorted(self.root.glob('*/resource.json'), reverse=True):
                if path.parent.name in hidden:
                    continue
                try:
                    self.run_path(path.parent.name)
                    data = json.loads(path.read_text(encoding='utf-8'))
                    metadata = data['metadata']
                    try:
                        date = datetime.strptime(path.parent.name.split('-')[0], '%Y%m%dT%H%M%S%fZ').replace(
                            tzinfo=timezone.utc).astimezone()
                    except ValueError:
                        date = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
                    records.append({'id': path.parent.name, 'filename': metadata['filename'],
                                    'time': date.strftime('%Y-%m-%d %H:%M:%S'),
                                    'status': '已解析 · 已有业务语义' if data.get('semantic_json') else
                                    ('已解析' if data.get('blocks') else '无有效文本')})
                except (OSError, ValueError, TypeError, KeyError):
                    continue
            return records

    def hide(self, run_id):
        with self.lock:
            self.run_path(run_id)
            hidden = self._hidden()
            hidden.add(run_id)
            self.hidden_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.hidden_path.with_name('history-hidden-' + uuid.uuid4().hex + '.tmp')
            try:
                temp.write_text(json.dumps(sorted(hidden)), encoding='utf-8')
                temp.replace(self.hidden_path)
            finally:
                temp.unlink(missing_ok=True)

    def load(self, run_id):
        with self.lock:
            if run_id in self._hidden():
                raise ValueError('该记录已从历史列表移除。')
            path = self.run_path(run_id)
            data = json.loads((path / 'resource.json').read_text(encoding='utf-8'))
            data['metadata'] = DocumentMetadata(**data['metadata'])
            data['blocks'] = [DocumentBlock(**{**item, 'bbox': BoundingBox.from_value(item.get('bbox'))})
                              for item in data['blocks']]
            entities = []
            for item in data['entities']:
                evidence = item['evidence']
                entities.append(Entity(**{**item, 'evidence': Evidence(**{
                    **evidence, 'bbox': BoundingBox.from_value(evidence.get('bbox'))})}))
            data['entities'] = entities
            data['relations'] = [Relation(**item) for item in data['relations']]
            data['quality_issues'] = [QualityIssue(**item) for item in data['quality_issues']]
            return ResourcePackage(**data), path
