"""Точки расширения для этапов 2 и 3. В baseline обе — пустые реализации.

Новая реализация добавляется сюда (или в отдельный модуль), регистрируется в
make_router / make_rewriter и включается флагом VND_ROUTER / VND_REWRITER только после
замера на корзине (см. docs/specs/002-routing.md и 003-dialog-context.md).
"""

from typing import Protocol

from vnd_assistant.config import Settings
from vnd_assistant.models import DocumentMeta, Turn


class Router(Protocol):
    def route(self, query: str, history: list[Turn], documents: list[DocumentMeta]) -> list[str] | None:
        """Возвращает doc_id, внутри которых искать, или None — искать по всему корпусу."""
        ...


class Rewriter(Protocol):
    def rewrite(self, question: str, history: list[Turn]) -> str:
        """Превращает уточнение («а если он просрочен?») в самостоятельный вопрос."""
        ...


class NoRouter:
    def route(self, query, history, documents):
        return None


class NoRewriter:
    def rewrite(self, question, history):
        return question


def make_router(settings: Settings, llm=None) -> Router:
    return NoRouter()


def make_rewriter(settings: Settings, llm=None) -> Rewriter:
    return NoRewriter()
