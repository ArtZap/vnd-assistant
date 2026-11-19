from dataclasses import dataclass, field


@dataclass
class DocumentMeta:
    doc_id: str
    title: str
    domain: str = ""
    doc_type: str = ""
    version: str = ""
    effective_date: str = ""
    source_path: str = ""


@dataclass
class Clause:
    """Пункт документа — минимальная единица поиска и цитирования."""

    doc_id: str
    number: str
    text: str
    heading: str = ""
    parent_number: str | None = None
    path: list[str] = field(default_factory=list)
    order: int = 0
    page: int | None = None

    @property
    def clause_id(self) -> str:
        return f"{self.doc_id}#{self.number}"


@dataclass
class ParsedDocument:
    meta: DocumentMeta
    clauses: list[Clause]


@dataclass
class RetrievedClause:
    clause: Clause
    doc_title: str
    score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None


@dataclass
class Turn:
    role: str
    content: str


@dataclass
class Citation:
    marker: int
    clause_id: str


@dataclass
class Answer:
    text: str
    query: str
    retrieved: list[RetrievedClause]
    citations: list[Citation]
    uncited_statements: list[str]
    invalid_markers: list[int]
    routed_doc_ids: list[str] | None = None
