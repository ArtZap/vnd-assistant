"""Хранилище в памяти с сохранением в JSON. Для тестов, CI и быстрого старта без БД."""

import json
import math
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np

from vnd_assistant.models import Clause, DocumentMeta, ParsedDocument
from vnd_assistant.store.base import Hit, index_text

TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    # грубый стемминг усечением; в Postgres вместо этого словарь russian (Snowball)
    return [w[:6] for w in TOKEN_RE.findall(text.lower()) if len(w) > 2]


class MemoryStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.docs: dict[str, DocumentMeta] = {}
        self.clauses: dict[str, Clause] = {}
        self.vectors: dict[str, dict[str, np.ndarray]] = {}
        if self.path and self.path.exists():
            self._load()
        self._rebuild_bm25()

    def upsert_document(self, doc: ParsedDocument, vectors: np.ndarray, model: str) -> None:
        doc_id = doc.meta.doc_id
        for cid in [c for c, cl in self.clauses.items() if cl.doc_id == doc_id]:
            del self.clauses[cid]
            for per_model in self.vectors.values():
                per_model.pop(cid, None)
        self.docs[doc_id] = doc.meta
        per_model = self.vectors.setdefault(model, {})
        for clause, vec in zip(doc.clauses, vectors, strict=True):
            self.clauses[clause.clause_id] = clause
            per_model[clause.clause_id] = np.asarray(vec, dtype=np.float32)
        self._rebuild_bm25()
        if self.path:
            self._save()

    def list_documents(self) -> list[DocumentMeta]:
        return list(self.docs.values())

    def _hit(self, cid: str, score: float) -> Hit:
        c = self.clauses[cid]
        return Hit(c, self.docs[c.doc_id].title, float(score))

    def _candidates(self, doc_ids: list[str] | None) -> list[str]:
        if doc_ids is None:
            return list(self.clauses)
        allowed = set(doc_ids)
        return [cid for cid, c in self.clauses.items() if c.doc_id in allowed]

    def dense_search(self, query_vec, model, k, doc_ids=None) -> list[Hit]:
        per_model = self.vectors.get(model, {})
        ids = [cid for cid in self._candidates(doc_ids) if cid in per_model]
        if not ids:
            return []
        scores = np.stack([per_model[cid] for cid in ids]) @ np.asarray(query_vec)
        order = np.argsort(-scores)[:k]
        return [self._hit(ids[i], scores[i]) for i in order]

    def _rebuild_bm25(self) -> None:
        self._tf: dict[str, Counter] = {}
        df: Counter = Counter()
        for cid, c in self.clauses.items():
            toks = tokenize(index_text(self.docs[c.doc_id].title, c))
            self._tf[cid] = Counter(toks)
            df.update(set(toks))
        n = max(len(self.clauses), 1)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        lengths = [sum(tf.values()) for tf in self._tf.values()]
        self._avgdl = (sum(lengths) / len(lengths)) if lengths else 1.0

    def sparse_search(self, query, k, doc_ids=None, k1: float = 1.5, b: float = 0.75) -> list[Hit]:
        q = set(tokenize(query))
        scored = []
        for cid in self._candidates(doc_ids):
            tf = self._tf[cid]
            dl = sum(tf.values())
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self._idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / self._avgdl))
            if s > 0:
                scored.append((s, cid))
        scored.sort(reverse=True)
        return [self._hit(cid, s) for s, cid in scored[:k]]

    def get_clauses(self, clause_ids: list[str]) -> list[Hit]:
        return [self._hit(cid, 0.0) for cid in clause_ids if cid in self.clauses]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "docs": [asdict(d) for d in self.docs.values()],
            "clauses": [asdict(c) for c in self.clauses.values()],
            "vectors": {m: {cid: v.tolist() for cid, v in vs.items()} for m, vs in self.vectors.items()},
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _load(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.docs = {d["doc_id"]: DocumentMeta(**d) for d in data["docs"]}
        self.clauses = {}
        for c in data["clauses"]:
            clause = Clause(**c)
            self.clauses[clause.clause_id] = clause
        self.vectors = {
            m: {cid: np.asarray(v, dtype=np.float32) for cid, v in vs.items()}
            for m, vs in data["vectors"].items()
        }
