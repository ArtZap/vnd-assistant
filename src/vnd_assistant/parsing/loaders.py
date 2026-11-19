"""Извлечение строк из PDF, DOCX и текстовых файлов с сохранением порядка и страниц."""

import re
from collections import Counter
from pathlib import Path

from vnd_assistant.parsing.structure import Line

PAGE_NUMBER_RE = re.compile(r"^(?:стр\.?\s*)?\d{1,4}(?:\s*(?:из|/)\s*\d{1,4})?$", re.IGNORECASE)


def load_lines(path: Path) -> list[Line]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return pdf_lines(path)
    if suffix == ".docx":
        return docx_lines(path)
    if suffix in {".txt", ".md"}:
        return [Line(t) for t in path.read_text(encoding="utf-8").splitlines()]
    raise ValueError(f"Неподдерживаемый формат: {path}")


def pdf_lines(path: Path) -> list[Line]:
    import pdfplumber

    pages: list[list[str]] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            pages.append([ln.strip() for ln in text.splitlines() if ln.strip()])

    # колонтитулы: строки, повторяющиеся в начале/конце большинства страниц
    edge = Counter()
    for lines in pages:
        for ln in set(lines[:2] + lines[-2:]):
            edge[ln] += 1
    threshold = max(3, len(pages) // 2)
    boilerplate = {ln for ln, c in edge.items() if c >= threshold}

    out: list[Line] = []
    for page_no, lines in enumerate(pages, start=1):
        for ln in lines:
            if ln in boilerplate or PAGE_NUMBER_RE.match(ln):
                continue
            out.append(Line(ln, page_no))
    return out


def docx_lines(path: Path) -> list[Line]:
    """Абзацы и таблицы DOCX в порядке следования.

    В ВНД номера пунктов часто проставлены автонумерацией Word и в тексте абзаца
    отсутствуют. Восстанавливаем их по numPr/ilvl с отдельными счётчиками для каждого
    списка. Это приближение: стили со сложными шаблонами номеров (1.1.а) не учитываются.
    """
    import docx
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(str(path))
    counters: dict[str, list[int]] = {}
    out: list[Line] = []

    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, document)
            text = para.text.strip()
            if not text:
                continue
            num_pr = _num_pr(para)
            if num_pr is not None and not re.match(r"^\d", text):
                num_id, level = num_pr
                levels = counters.setdefault(num_id, [])
                while len(levels) <= level:
                    levels.append(0)
                levels[level] += 1
                del levels[level + 1 :]
                number = ".".join(str(n or 1) for n in levels[: level + 1])
                text = f"{number}. {text}"
            out.append(Line(text))
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    value = cell.text.strip()
                    if value and (not cells or cells[-1] != value):
                        cells.append(value)
                if cells:
                    out.append(Line(" | ".join(cells)))
    return out


def _num_pr(para) -> tuple[str, int] | None:
    from docx.oxml.ns import qn

    ppr = para._p.pPr
    if ppr is None or ppr.numPr is None:
        return None
    num_id = ppr.numPr.find(qn("w:numId"))
    ilvl = ppr.numPr.find(qn("w:ilvl"))
    if num_id is None or num_id.get(qn("w:val")) == "0":
        return None
    level = int(ilvl.get(qn("w:val"))) if ilvl is not None else 0
    return num_id.get(qn("w:val")), level
