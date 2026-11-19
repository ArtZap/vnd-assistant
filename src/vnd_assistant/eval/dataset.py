import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from vnd_assistant.models import Turn


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class GoldenItem(BaseModel):
    """Одна строка корзины. Формат описан в docs/golden_dataset.md."""

    id: str
    question: str
    history: list[HistoryTurn] = Field(default_factory=list)
    expected_doc_ids: list[str] = Field(default_factory=list)
    expected_clause_ids: list[str] = Field(default_factory=list)
    reference_answer: str = ""
    answerable: bool = True
    domain: str = ""
    tags: list[str] = Field(default_factory=list)
    source: Literal["manual", "feedback", "generated"] = "manual"

    @model_validator(mode="after")
    def _check(self):
        if self.answerable and not self.expected_clause_ids:
            raise ValueError(f"{self.id}: для answerable=true нужны expected_clause_ids")
        docs_from_clauses = {c.split("#", 1)[0] for c in self.expected_clause_ids}
        if not self.expected_doc_ids:
            self.expected_doc_ids = sorted(docs_from_clauses)
        elif not docs_from_clauses <= set(self.expected_doc_ids):
            raise ValueError(f"{self.id}: пункты ссылаются на документы вне expected_doc_ids")
        return self

    def history_turns(self) -> list[Turn]:
        return [Turn(h.role, h.content) for h in self.history]


def load_golden(path: Path) -> list[GoldenItem]:
    items = []
    with path.open(encoding="utf-8") as f:
        for n, line in enumerate(f, start=1):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            try:
                items.append(GoldenItem.model_validate_json(line))
            except Exception as e:
                raise ValueError(f"{path}:{n}: {e}") from e
    ids = [i.id for i in items]
    dups = {i for i in ids if ids.count(i) > 1}
    if dups:
        raise ValueError(f"{path}: повторяющиеся id: {sorted(dups)}")
    return items


def dump_golden(items: list[GoldenItem], path: Path, append: bool = True) -> None:
    with path.open("a" if append else "w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item.model_dump(), ensure_ascii=False) + "\n")
