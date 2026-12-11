from __future__ import annotations

import hashlib
import importlib.metadata
import json
import shutil
import threading
import uuid
from dataclasses import asdict
from pathlib import Path

from document_and_text_data_resource_construction_system.models import BoundingBox, DocumentBlock, ParseResult


class ParseCache:
    VERSION = 2

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()

    def key(self, sha, suffix, engine):
        versions = {}
        for name in (
            'paddleocr', 'paddlepaddle', 'PyMuPDF', 'pypdf', 'markitdown',
            'mammoth', 'pdfplumber', 'python-pptx', 'openpyxl',
        ):
            try:
                versions[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                versions[name] = None
        profile = {'sha256': sha, 'suffix': suffix.lower(), 'engine': engine,
                   'cache_version': self.VERSION, 'parser_profile': 'markitdown-fastpath-ppstructure-scan-v1', 'versions': versions}
        return hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()

    def load(self, key: str, visual_dir: Path):
        folder = self.root / key
        try:
            data = json.loads((folder / 'parse_result.json').read_text(encoding='utf-8'))
            if data.pop('cache_version') != self.VERSION:
                return None
            blocks = []
            for item in data['blocks']:
                item['bbox'] = BoundingBox.from_value(item.get('bbox'))
                blocks.append(DocumentBlock(**item))
            data['blocks'] = blocks
            paths = []
            for name in data['visual_paths']:
                # Cache manifests must not escape their artifact directory.
                if Path(name).name != name or not (folder / 'visuals' / name).is_file():
                    return None
                visual_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(folder / 'visuals' / name, visual_dir / name)
                paths.append(str(visual_dir / name))
            data['visual_paths'] = paths
            return ParseResult(**data)
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def save(self, key: str, result: ParseResult):
        if not result.blocks:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / key
        temp = self.root / (key + '.tmp-' + uuid.uuid4().hex)
        temp.mkdir()
        try:
            data = asdict(result)
            names = []
            for path in result.visual_paths:
                source = Path(path)
                (temp / 'visuals').mkdir(exist_ok=True)
                shutil.copy2(source, temp / 'visuals' / source.name)
                names.append(source.name)
            data['visual_paths'] = names
            data['cache_version'] = self.VERSION
            (temp / 'parse_result.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            # Manifest replacement is atomic; readers never see partial JSON.
            target.mkdir(exist_ok=True)
            if (temp / 'visuals').exists():
                shutil.copytree(temp / 'visuals', target / 'visuals', dirs_exist_ok=True)
            (temp / 'parse_result.json').replace(target / 'parse_result.json')
        finally:
            shutil.rmtree(temp)
