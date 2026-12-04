"""Поисковый индекс в памяти процесса: косинусная близость (numpy) и BM25 со стеммингом.

Корпус ВНД — тысячи пунктов, поэтому точный перебор занимает миллисекунды
и отдельная векторная БД не нужна.
"""

import math
import re
import sys
from collections import Counter

import numpy as np

from vnd_assistant.models import Clause
from vnd_assistant.store.base import Hit, index_text

TOKEN_RE = re.compile(r"\w+", re.UNICODE)

# Лёгкий стеммер для русского: отсекает самое длинное подходящее окончание,
# оставляя основу не короче 4 букв. Слабее Snowball, но без внешних зависимостей.
_ENDINGS = sorted(
    """
    иями ями ами ого его ому ему ыми ими ией иях ях ах ов ев ий ый ой ая яя ое ее ые ие ую юю
    ом ем ам ям ия ья ье ию ью ей ии ость ости остью ться тся ется ются ует уют ит ят ет ут ют
    ать ять ить еть ала ила ало ило али или ешь ишь ем им а я о е ы и у ю ь й
    """.split(),
    key=len,
    reverse=True,
)
_STOP = set(
    "и в во на не что по с со к ко о об от до из за для при или а но же ли бы как так это его ее их "
    "такое такой такая такие какой какая какие каков сколько кто кому когда где".split()
)


def stem(word: str) -> str:
    w = word.lower().replace("ё", "е")
    if not w.isalpha() or len(w) <= 4:
        return w
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[: -len(end)]
    return w


def tokenize(text: str) -> list[str]:
    return [stem(w) for w in TOKEN_RE.findall(text) if w.lower() not in _STOP and len(w) > 1]


class SearchIndex:
    def __init__(self, clauses: list[Clause], titles: dict[str, str]):
        self.clauses = clauses
        self.titles = titles
        self.pos = {c.clause_id: i for i, c in enumerate(clauses)}
        self.doc_of = np.array([c.doc_id for c in clauses], dtype=object)
        self.vectors: dict[str, np.ndarray] = {}
        self._warned_models: set[str] = set()

        self._tf: list[Counter] = []
        df: Counter = Counter()
        for c in clauses:
            toks = tokenize(index_text(titles[c.doc_id], c))
            self._tf.append(Counter(toks))
            df.update(set(toks))
        n = max(len(clauses), 1)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avgdl = (sum(self._len) / len(self._len)) if self._len else 1.0

    def _mask(self, doc_ids: list[str] | None) -> np.ndarray:
        if doc_ids is None:
            return np.ones(len(self.clauses), dtype=bool)
        return np.isin(self.doc_of, list(doc_ids))

    def _hit(self, i: int, score: float) -> Hit:
        c = self.clauses[i]
        return Hit(c, self.titles[c.doc_id], float(score))

    def dense(self, query_vec: np.ndarray, model: str, k: int, doc_ids=None) -> list[Hit]:
        if not len(self.clauses):
            return []
        matrix = self.vectors.get(model)
        if matrix is None:
            if model not in self._warned_models:
                self._warned_models.add(model)
                avail = sorted(self.vectors.keys()) or ["нет ни одной"]
                print(
                    f"[!] В индексе нет эмбеддингов для модели '{model}' (в базе: {avail}). "
                    "Dense-поиск отключён — работает только BM25! Переиндексируйте: vnd ingest <catalog.csv>",
                    file=sys.stderr,
                )
            return []
        scores = matrix @ np.asarray(query_vec, dtype=np.float32)
        scores = np.where(self._mask(doc_ids), scores, -np.inf)
        order = [i for i in np.argsort(-scores)[:k] if np.isfinite(scores[i])]
        return [self._hit(i, scores[i]) for i in order]

    def sparse(self, query: str, k: int, doc_ids=None, k1: float = 1.5, b: float = 0.75) -> list[Hit]:
        q = set(tokenize(query))
        mask = self._mask(doc_ids)
        scored = []
        for i, tf in enumerate(self._tf):
            if not mask[i]:
                continue
            s = 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self._idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * self._len[i] / self._avgdl))
            if s > 0:
                scored.append((s, i))
        scored.sort(reverse=True)
        return [self._hit(i, s) for s, i in scored[:k]]
