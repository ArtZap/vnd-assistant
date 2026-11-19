"""Восстановление структуры пунктов ВНД из потока строк.

На вход — строки текста (с номером страницы, если известен), на выход — список пунктов
с номерами вида 3.2.1, родителем и путём заголовков. Номер пункта считается началом
нового пункта, только если он правдоподобно продолжает нумерацию (следующий сосед,
первый дочерний или следующий пункт одного из предков). Это отсекает внутренние
перечисления «1. … 2. …» внутри пункта и строки, случайно начинающиеся с числа.
"""

import re
from dataclasses import dataclass

from vnd_assistant.models import Clause

CLAUSE_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,3}){0,5})(\.?)\s+(\S.*)$")
CHAPTER_RE = re.compile(r"^(?:глава|раздел)\s+(\d+|[IVXLC]+)\.?\s*(.*)$", re.IGNORECASE)
APPENDIX_RE = re.compile(r"^приложение\s*(?:№\s*)?(\d+)?\.?\s*(.*)$", re.IGNORECASE)
LIST_ITEM_RE = re.compile(r"^(?:[а-яa-z]\)|\d{1,2}\)|[-–—•])\s")

PREAMBLE = "преамбула"
MAX_STEP = 3
HEADING_MAX_LEN = 120


@dataclass
class Line:
    text: str
    page: int | None = None


def _parse_number(number: str) -> list[int]:
    return [int(p) for p in number.split(".")]


def is_plausible_next(prev: list[int] | None, new: list[int]) -> bool:
    """Допустимые переходы: в первый подпункт (3.2 → 3.2.1), к следующему соседу
    (3.2 → 3.3) или следующему пункту предка (3.2.4 → 4), в том числе сразу в его первый
    подпункт (1.3 → 2.1, когда «Глава 2» не пронумерована). Пропуск до MAX_STEP номеров
    допускается на случай потерянных при извлечении строк."""
    if prev is None:
        return all(n <= MAX_STEP for n in new)
    if len(new) > len(prev) and new[: len(prev)] == prev:
        rest = new[len(prev) :]
        if rest[0] <= MAX_STEP and all(n == 1 for n in rest[1:]):
            return True
    for depth in range(min(len(prev), len(new))):
        if new[:depth] != prev[:depth]:
            break
        step = new[depth] - prev[depth]
        if 1 <= step <= MAX_STEP and all(n == 1 for n in new[depth + 1 :]):
            return True
    return False


class _Builder:
    def __init__(self, doc_id: str):
        self.doc_id = doc_id
        self.clauses: list[Clause] = []
        self.current: Clause | None = None
        self.current_lines: list[str] = []
        self.prev_number: list[int] | None = None
        self.prefix = ""
        self.chapter_title = ""
        self.titles: dict[str, str] = {}
        self.seen_ids: set[str] = set()

    def flush(self) -> None:
        if self.current is None:
            return
        text = _join_lines(self.current_lines)
        if text:
            self.current.text = text
            self.current.order = len(self.clauses)
            self.clauses.append(self.current)
            if len(text) <= HEADING_MAX_LEN:
                self.titles[self.current.number] = text
        self.current = None
        self.current_lines = []

    def start(self, number: str, first_text: str, page: int | None, parent: str | None) -> None:
        self.flush()
        unique = number
        n = 2
        while f"{self.doc_id}#{unique}" in self.seen_ids:
            unique = f"{number}~{n}"
            n += 1
        self.seen_ids.add(f"{self.doc_id}#{unique}")
        path = [self.chapter_title] if self.chapter_title else []
        ancestor = parent
        chain = []
        while ancestor:
            if ancestor in self.titles:
                chain.append(self.titles[ancestor])
            ancestor = ancestor.rsplit(".", 1)[0] if "." in ancestor.split("/")[-1] else None
        path.extend(reversed(chain))
        self.current = Clause(
            doc_id=self.doc_id,
            number=unique,
            text="",
            heading=path[-1] if path else "",
            parent_number=parent,
            path=path,
            page=page,
        )
        self.current_lines = [first_text] if first_text else []


def _join_lines(lines: list[str]) -> str:
    out: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if out and not LIST_ITEM_RE.match(line) and not out[-1].endswith((":", ";")):
            prev = out[-1]
            if prev.endswith("-") and not prev.endswith(" -"):
                out[-1] = prev[:-1] + line
            else:
                out[-1] = prev + " " + line
        else:
            out.append(line)
    return "\n".join(out).strip()


def build_clauses(doc_id: str, lines: list[Line]) -> list[Clause]:
    b = _Builder(doc_id)
    for line in lines:
        text = line.text.strip()
        if not text:
            continue

        m = APPENDIX_RE.match(text)
        if m and (m.group(1) or not m.group(2)):
            num = m.group(1) or "1"
            b.prefix = f"прил.{num}/"
            b.prev_number = None
            b.chapter_title = f"Приложение {num}"
            b.start(f"прил.{num}", text, line.page, None)
            continue

        m = CHAPTER_RE.match(text)
        if m:
            b.flush()
            b.chapter_title = text
            continue

        m = CLAUSE_RE.match(text)
        if m:
            number, dot, rest = m.groups()
            parts = _parse_number(number)
            # одиночное число без точки («5 000 руб.») — не номер пункта;
            # «2.» сразу после строки на «:» или «;» — продолжение перечисления внутри пункта
            in_list = (
                len(parts) == 1 and b.current_lines and b.current_lines[-1].rstrip().endswith((":", ";"))
            )
            if (len(parts) > 1 or dot) and not in_list and is_plausible_next(b.prev_number, parts):
                parent = ".".join(map(str, parts[:-1])) if len(parts) > 1 else None
                full = b.prefix + number
                b.start(full, rest, line.page, b.prefix + parent if parent else None)
                b.prev_number = parts
                continue

        if b.current is None:
            b.start(PREAMBLE, "", line.page, None)
        b.current_lines.append(text)

    b.flush()
    return b.clauses
