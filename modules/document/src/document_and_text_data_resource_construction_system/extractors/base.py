from __future__ import annotations

from abc import ABC, abstractmethod

from document_and_text_data_resource_construction_system.models import DocumentBlock, Entity, Relation


class SemanticExtractor(ABC):
    name = "abstract-extractor"

    @abstractmethod
    def extract(
        self, document_id: str, blocks: list[DocumentBlock], markdown: str
    ) -> tuple[list[Entity], list[Relation]]:
        raise NotImplementedError

