from dataclasses import dataclass
from typing import Protocol

import numpy as np

from vnd_assistant.models import Clause, DocumentMeta, ParsedDocument


@dataclass
class Hit:
    clause: Clause
    doc_title: str
    score: float


def index_text(doc_title: str, clause: Clause) -> str:
    """Текст, по которому строится эмбеддинг: название документа и путь заголовков
    помогают отличать одинаковые по смыслу пункты разных документов."""
    path = " / ".join(p for p in clause.path if p)
    head = f"{doc_title}. {path}. " if path else f"{doc_title}. "
    return f"{head}п. {clause.number}. {clause.text}"


class Store(Protocol):
    def upsert_document(self, doc: ParsedDocument, vectors: np.ndarray, model: str) -> None: ...

    def list_documents(self) -> list[DocumentMeta]: ...

    def dense_search(
        self, query_vec: np.ndarray, model: str, k: int, doc_ids: list[str] | None = None
    ) -> list[Hit]: ...

    def sparse_search(self, query: str, k: int, doc_ids: list[str] | None = None) -> list[Hit]: ...

    def get_clauses(self, clause_ids: list[str]) -> list[Hit]: ...
