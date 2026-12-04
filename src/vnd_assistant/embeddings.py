import re
import zlib
from typing import Protocol

import numpy as np

from vnd_assistant.config import Settings

WORD_RE = re.compile(r"\w+", re.UNICODE)


class Embeddings(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype(np.float32)


class HashEmbeddings:
    """Детерминированные эмбеддинги на хешировании символьных n-грамм.

    Нужны для тестов и CI: без сети и без скачивания моделей. Для замеров качества
    не годятся — используйте gigachat или sentence-transformers.
    """

    def __init__(self, dim: int = 512):
        self.dim = dim
        self.name = f"hash-{dim}"

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for word in WORD_RE.findall(text.lower()):
            padded = f"<{word}>"
            for n in (3, 4, 5):
                for i in range(max(1, len(padded) - n + 1)):
                    v[zlib.crc32(padded[i : i + n].encode()) % self.dim] += 1.0
        return v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.stack([self._vec(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]


class SentenceTransformerEmbeddings:
    """Локальная модель. Для e5 добавляются префиксы query:/passage:.

    Если скачивание с Hugging Face закрыто, укажите в VND_EMBEDDINGS_MODEL путь к папке
    с моделью, скопированной заранее (например, D:/models/multilingual-e5-small)."""

    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model)
        self.name = f"st:{model}"
        get_dim = getattr(self.model, "get_embedding_dimension", self.model.get_sentence_embedding_dimension)
        self.dim = get_dim()
        self._e5 = "e5" in model.lower()

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if self._e5:
            texts = [f"passage: {t}" for t in texts]
        return _normalize(np.asarray(self.model.encode(texts, batch_size=32)))

    def embed_query(self, text: str) -> np.ndarray:
        q = f"query: {text}" if self._e5 else text
        return _normalize(np.asarray(self.model.encode([q])))[0]


class GigaChatEmbeddings:
    def __init__(self, settings: Settings):
        from langchain_gigachat import GigaChatEmbeddings as _Emb

        from vnd_assistant.llm import _supports_ssl_context, gigachat_kwargs

        kwargs = gigachat_kwargs(settings, _supports_ssl_context(_Emb))
        kwargs.pop("timeout", None)
        self._emb = _Emb(model=settings.gigachat_embeddings_model, **kwargs)
        self.name = f"gigachat:{settings.gigachat_embeddings_model}"
        self.dim = len(self._emb.embed_query("проверка"))

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.asarray(self._emb.embed_documents(texts)))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(np.asarray([self._emb.embed_query(text)]))[0]


def make_embeddings(settings: Settings) -> Embeddings:
    if settings.embeddings == "hash":
        return HashEmbeddings()
    if settings.embeddings == "sentence-transformers":
        return SentenceTransformerEmbeddings(settings.embeddings_model)
    return GigaChatEmbeddings(settings)
