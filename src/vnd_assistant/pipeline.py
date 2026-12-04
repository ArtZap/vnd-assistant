from dataclasses import asdict
from pathlib import Path

from vnd_assistant.config import Settings
from vnd_assistant.dialog import Rewriter, Router, make_rewriter, make_router
from vnd_assistant.embeddings import Embeddings, make_embeddings
from vnd_assistant.generation import check_citations, generate
from vnd_assistant.llm import LLM, make_llm
from vnd_assistant.models import Answer, DocumentMeta, Turn
from vnd_assistant.parsing import parse_catalog, parse_document
from vnd_assistant.retrieval import HybridRetriever
from vnd_assistant.store import Store, index_text, make_store


def ingest(
    store: Store,
    embeddings: Embeddings,
    catalog: Path,
    max_clause_chars: int = 1200,
    clause_overlap: int = 150,
) -> list[tuple[str, int]]:
    """Индексирует все документы из catalog.csv. Возвращает [(doc_id, число пунктов)]."""
    report = []
    for doc in parse_catalog(catalog, max_clause_chars, clause_overlap):
        texts = [index_text(doc.meta.title, c) for c in doc.clauses]
        vectors = embeddings.embed_documents(texts) if texts else []
        store.upsert_document(doc, vectors, embeddings.name)
        report.append((doc.meta.doc_id, len(doc.clauses)))
    return report


def ingest_file(
    store: Store,
    embeddings: Embeddings,
    path: Path,
    meta: DocumentMeta,
    max_clause_chars: int = 1200,
    clause_overlap: int = 150,
) -> int:
    doc = parse_document(path, meta, max_clause_chars, clause_overlap)
    texts = [index_text(meta.title, c) for c in doc.clauses]
    store.upsert_document(doc, embeddings.embed_documents(texts), embeddings.name)
    return len(doc.clauses)


class Assistant:
    """rewrite → route → retrieve → generate → check citations."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        embeddings: Embeddings,
        llm: LLM,
        router: Router,
        rewriter: Rewriter,
    ):
        self.settings = settings
        self.store = store
        self.embeddings = embeddings
        self.llm = llm
        self.router = router
        self.rewriter = rewriter
        self.retriever = HybridRetriever(
            store, embeddings, settings.dense_k, settings.sparse_k, settings.rrf_k
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "Assistant":
        llm = make_llm(settings)
        return cls(
            settings,
            make_store(settings),
            make_embeddings(settings),
            llm,
            make_router(settings, llm),
            make_rewriter(settings, llm),
        )

    def config(self) -> dict:
        """Слепок конфигурации — пишется в каждый прогон корзины и в журнал диалогов."""
        keys = [
            "store",
            "embeddings",
            "llm",
            "llm_model",
            "top_k",
            "dense_k",
            "sparse_k",
            "rrf_k",
            "max_clause_chars",
            "clause_overlap",
            "router",
            "rewriter",
        ]
        cfg = {k: v for k, v in self.settings.model_dump().items() if k in keys}
        cfg["embeddings_name"] = self.embeddings.name
        cfg["llm_name"] = self.llm.name
        return cfg

    def answer(self, question: str, history: list[Turn] | None = None) -> Answer:
        history = history or []
        query = self.rewriter.rewrite(question, history)
        doc_ids = self.router.route(query, history, self.store.list_documents())
        retrieved = self.retriever.search(query, self.settings.top_k, doc_ids)
        text = generate(self.llm, query, retrieved)
        citations, uncited, invalid = check_citations(text, retrieved)
        return Answer(text, query, retrieved, citations, uncited, invalid, doc_ids)


def answer_to_dict(a: Answer) -> dict:
    return {
        "text": a.text,
        "query": a.query,
        "routed_doc_ids": a.routed_doc_ids,
        "citations": [asdict(c) for c in a.citations],
        "uncited_statements": a.uncited_statements,
        "invalid_markers": a.invalid_markers,
        "retrieved": [
            {
                "clause_id": r.clause.clause_id,
                "score": round(r.score, 5),
                "dense_rank": r.dense_rank,
                "sparse_rank": r.sparse_rank,
            }
            for r in a.retrieved
        ],
    }
