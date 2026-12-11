from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from document_and_text_data_resource_construction_system.models import ParseResult


class ParserUnavailableError(RuntimeError):
    pass


class UnsupportedDocumentError(RuntimeError):
    pass


class DocumentParser(ABC):
    @abstractmethod
    def supports(self, path: Path) -> bool:
        raise NotImplementedError

    @abstractmethod
    def parse(self, path: Path, visual_output_dir: Path | None = None) -> ParseResult:
        raise NotImplementedError

