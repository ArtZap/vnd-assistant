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
        is_table = " | " in line or (bool(out) and " | " in out[-1])
        if out and not is_table and not LIST_ITEM_RE.match(line) and not out[-1].endswith((":", ";")):
            prev = out[-1]
            if prev.endswith("-") and not prev.endswith(" -"):
                out[-1] = prev[:-1] + line
            else:
                out[-1] = prev + " " + line
        else:
            out.append(line)
    return "\n".join(out).strip()


def _split_piece(text: str, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    step = max(max_chars - overlap, max_chars // 2, 1)
    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            # стараемся резать по границе предложения или пробелу
            cut = max(text.rfind(". ", start + step // 2, end), text.rfind("; ", start + step // 2, end))
            if cut != -1:
                end = cut + 1
            else:
                sp = text.rfind(" ", start + step // 2, end)
                if sp != -1:
                    end = sp
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def _chunk_text(text: str, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) == 1:
        return _split_piece(text, max_chars, overlap)

    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    table_header = ""

    for idx, ln in enumerate(lines):
        is_table_row = " | " in ln
        # Запоминаем первую строку таблицы как шапку, если за ней идут ещё табличные строки
        if is_table_row and not table_header:
            if idx + 1 < len(lines) and " | " in lines[idx + 1] and len(ln) < max_chars // 3:
                table_header = ln
        elif not is_table_row:
            table_header = ""

        if len(ln) > max_chars:
            if buf and buf != [table_header]:
                chunks.append("\n".join(buf))
                buf = [table_header] if table_header else []
                buf_len = len(table_header)
            limit = max_chars - (len(table_header) + 1 if table_header else 0)
            for piece in _split_piece(ln, max(limit, max_chars // 2), overlap):
                chunks.append(f"{table_header}\n{piece}" if table_header else piece)
            continue

        add_len = len(ln) + (1 if buf else 0)
        if buf and buf != [table_header] and buf_len + add_len > max_chars:
            chunks.append("\n".join(buf))
            carry = buf[-1] if (not table_header and overlap > 0 and len(buf[-1]) <= overlap) else ""
            buf = ([table_header] if table_header else []) + ([carry] if carry else [])
            buf_len = sum(len(x) for x in buf) + max(len(buf) - 1, 0)

        buf.append(ln)
        buf_len += len(ln) + (1 if len(buf) > 1 else 0)

    if buf and buf != [table_header]:
        chunks.append("\n".join(buf))
    return chunks or [text]


def split_long_clauses(clauses: list[Clause], max_chars: int = 1200, overlap: int = 150) -> list[Clause]:
    """Режет слишком длинные пункты и таблицы на перекрывающиеся части с суффиксом ~чN."""
    if max_chars <= 0:
        return clauses
    out: list[Clause] = []
    for c in clauses:
        parts = _chunk_text(c.text, max_chars, overlap)
        if len(parts) == 1:
            c.order = len(out)
            out.append(c)
            continue
        for i, part in enumerate(parts, start=1):
            out.append(
                Clause(
                    doc_id=c.doc_id,
                    number=f"{c.number}~ч{i}",
                    text=part,
                    heading=c.heading,
                    parent_number=c.parent_number,
                    path=list(c.path),
                    order=len(out),
                    page=c.page,
                )
            )
    return out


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
