import re

from vnd_assistant.llm import LLM
from vnd_assistant.models import Citation, RetrievedClause, Turn

SYSTEM_PROMPT = """Ты — помощник риск-менеджера банка. Отвечаешь только по пунктам \
внутренних нормативных документов, приведённым в контексте (включая таблицы, термины и определения).

Правила:
1. Каждое предложение ответа заканчивай ссылкой на пункт в квадратных скобках: [1], [2] или [1][3] — \
даже если несколько предложений взяты из одного пункта.
2. Не используй знания вне контекста. Если в пунктах ответа нет, ответь ровно:
   «В найденных пунктах ответа нет.»
3. Если пункты разных документов противоречат друг другу, укажи это и сошлись на оба.
4. Пиши кратко и по существу, без вступлений."""

NO_ANSWER = "В найденных пунктах ответа нет."

MARKER_RE = re.compile(r"\[(\d+)\]")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9«\"(-])|\n+")


def format_context(retrieved: list[RetrievedClause]) -> str:
    blocks = []
    for i, r in enumerate(retrieved, start=1):
        c = r.clause
        blocks.append(f"[{i}] Документ «{r.doc_title}», п. {c.number}\n{c.text}")
    return "\n\n".join(blocks)


def build_user_prompt(question: str, retrieved: list[RetrievedClause]) -> str:
    return f"Контекст:\n\n{format_context(retrieved)}\n\nВопрос: {question}"


def split_statements(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(text) if s and len(s.strip()) > 3]


def check_citations(
    text: str, retrieved: list[RetrievedClause]
) -> tuple[list[Citation], list[str], list[int]]:
    """Ссылки ответа → пункты; утверждения без ссылок и ссылки на несуществующие номера."""
    citations: dict[int, Citation] = {}
    invalid: set[int] = set()
    for m in MARKER_RE.finditer(text):
        n = int(m.group(1))
        if 1 <= n <= len(retrieved):
            citations.setdefault(n, Citation(n, retrieved[n - 1].clause.clause_id))
        else:
            invalid.add(n)
    uncited = []
    if text.strip() != NO_ANSWER:
        uncited = [s for s in split_statements(text) if not MARKER_RE.search(s)]
    return sorted(citations.values(), key=lambda c: c.marker), uncited, sorted(invalid)


def generate(
    llm: LLM, question: str, retrieved: list[RetrievedClause], history: list[Turn] | None = None
) -> str:
    if not retrieved:
        return NO_ANSWER
    messages = list(history or []) + [Turn("user", build_user_prompt(question, retrieved))]
    return llm.complete(SYSTEM_PROMPT, messages).strip()
