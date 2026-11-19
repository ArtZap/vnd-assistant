"""Гибридный поиск: dense (эмбеддинги) + sparse (полнотекст), слияние через RRF.

doc_ids ограничивает поиск документами, которые выбрал роутер (этап 2).
"""

from vnd_assistant.embeddings import Embeddings
from vnd_assistant.models import RetrievedClause
from vnd_assistant.store.base import Store


class HybridRetriever:
    def __init__(
        self, store: Store, embeddings: Embeddings, dense_k: int = 30, sparse_k: int = 30, rrf_k: int = 60
    ):
        self.store = store
        self.embeddings = embeddings
        self.dense_k = dense_k
        self.sparse_k = sparse_k
        self.rrf_k = rrf_k

    def search(self, query: str, top_k: int, doc_ids: list[str] | None = None) -> list[RetrievedClause]:
        dense = self.store.dense_search(
            self.embeddings.embed_query(query), self.embeddings.name, self.dense_k, doc_ids
        )
        sparse = self.store.sparse_search(query, self.sparse_k, doc_ids)

        merged: dict[str, RetrievedClause] = {}
        for rank, hit in enumerate(dense, start=1):
            rc = merged.setdefault(hit.clause.clause_id, RetrievedClause(hit.clause, hit.doc_title, 0.0))
            rc.dense_rank = rank
            rc.score += 1.0 / (self.rrf_k + rank)
        for rank, hit in enumerate(sparse, start=1):
            rc = merged.setdefault(hit.clause.clause_id, RetrievedClause(hit.clause, hit.doc_title, 0.0))
            rc.sparse_rank = rank
            rc.score += 1.0 / (self.rrf_k + rank)

        return sorted(merged.values(), key=lambda r: r.score, reverse=True)[:top_k]
