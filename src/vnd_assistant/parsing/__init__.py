import csv
from pathlib import Path

from vnd_assistant.models import DocumentMeta, ParsedDocument
from vnd_assistant.parsing.loaders import load_lines
from vnd_assistant.parsing.structure import build_clauses

CATALOG_FIELDS = ["doc_id", "title", "domain", "doc_type", "version", "effective_date", "path"]


def parse_document(path: Path, meta: DocumentMeta) -> ParsedDocument:
    lines = load_lines(path)
    meta.source_path = str(path)
    return ParsedDocument(meta=meta, clauses=build_clauses(meta.doc_id, lines))


def read_catalog(catalog: Path) -> list[tuple[Path, DocumentMeta]]:
    """catalog.csv лежит рядом с документами; path — относительно каталога."""
    items = []
    with catalog.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            meta = DocumentMeta(**{k: (row.get(k) or "").strip() for k in CATALOG_FIELDS[:-1]})
            items.append((catalog.parent / row["path"].strip(), meta))
    return items


def parse_catalog(catalog: Path) -> list[ParsedDocument]:
    return [parse_document(path, meta) for path, meta in read_catalog(catalog)]
