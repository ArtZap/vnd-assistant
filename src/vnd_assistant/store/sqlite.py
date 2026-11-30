"""SQLite: всё хранилище в одном файле, без сервера и без установки.

SQLite входит в стандартную библиотеку Python, поэтому работает на любой машине,
где есть Python, в том числе без прав администратора и без Docker. Схема та же, что
в db/migrations/001_init.sql для PostgreSQL; массивы и JSON хранятся как текст JSON,
векторы — как BLOB float32. Поиск идёт по индексу в памяти (store/index.py),
который перестраивается после индексации документов.
"""

import json
import sqlite3
import uuid
from pathlib import Path

import numpy as np

from vnd_assistant.models import Answer, Clause, DocumentMeta, ParsedDocument
from vnd_assistant.store.base import Hit
from vnd_assistant.store.index import SearchIndex

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY, title TEXT NOT NULL, domain TEXT NOT NULL DEFAULT '',
    doc_type TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '',
    effective_date TEXT NOT NULL DEFAULT '', source_path TEXT NOT NULL DEFAULT '',
    ingested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS clauses (
    clause_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    number TEXT NOT NULL, parent_number TEXT, heading TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '[]', text TEXT NOT NULL, ord INTEGER NOT NULL, page INTEGER
);
CREATE INDEX IF NOT EXISTS clauses_doc_idx ON clauses (doc_id, ord);
CREATE TABLE IF NOT EXISTS clause_embeddings (
    clause_id TEXT NOT NULL REFERENCES clauses (clause_id) ON DELETE CASCADE,
    model TEXT NOT NULL, dim INTEGER NOT NULL, embedding BLOB NOT NULL,
    PRIMARY KEY (clause_id, model)
);
CREATE TABLE IF NOT EXISTS dialogs (
    dialog_id TEXT PRIMARY KEY, user_label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    dialog_id TEXT NOT NULL REFERENCES dialogs (dialog_id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL, rewritten_query TEXT, routed_doc_ids TEXT,
    retrieved TEXT, citations TEXT, config TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS messages_dialog_idx ON messages (dialog_id, message_id);
CREATE TABLE IF NOT EXISTS feedback (
    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages (message_id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
    comment TEXT NOT NULL DEFAULT '', correct_clause_ids TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS golden_candidates (
    candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL, history TEXT NOT NULL DEFAULT '[]',
    expected_doc_ids TEXT NOT NULL DEFAULT '[]', expected_clause_ids TEXT NOT NULL DEFAULT '[]',
    reference_answer TEXT NOT NULL DEFAULT '',
    source_message_id INTEGER REFERENCES messages (message_id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'approved', 'rejected', 'exported')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS eval_runs (
    run_id TEXT PRIMARY KEY, git_sha TEXT NOT NULL DEFAULT '', golden_path TEXT NOT NULL DEFAULT '',
    config TEXT NOT NULL, metrics TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS eval_results (
    run_id TEXT NOT NULL REFERENCES eval_runs (run_id) ON DELETE CASCADE,
    question_id TEXT NOT NULL, metrics TEXT NOT NULL, answer TEXT NOT NULL, retrieved TEXT NOT NULL,
    PRIMARY KEY (run_id, question_id)
);
"""


class SqliteStore:
    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._index: SearchIndex | None = None

    # --- корпус и поиск ---

    def upsert_document(self, doc: ParsedDocument, vectors: np.ndarray, model: str) -> None:
        m = doc.meta
        with self.conn:
            self.conn.execute("DELETE FROM documents WHERE doc_id = ?", (m.doc_id,))
            self.conn.execute(
                "INSERT INTO documents (doc_id, title, domain, doc_type, version, effective_date,"
                " source_path) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (m.doc_id, m.title, m.domain, m.doc_type, m.version, m.effective_date, m.source_path),
            )
            self.conn.executemany(
                "INSERT INTO clauses (clause_id, doc_id, number, parent_number, heading, path,"
                " text, ord, page) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        c.clause_id,
                        c.doc_id,
                        c.number,
                        c.parent_number,
                        c.heading,
                        json.dumps(c.path, ensure_ascii=False),
                        c.text,
                        c.order,
                        c.page,
                    )
                    for c in doc.clauses
                ],
            )
            self.conn.executemany(
                "INSERT INTO clause_embeddings (clause_id, model, dim, embedding) VALUES (?, ?, ?, ?)",
                [
                    (c.clause_id, model, len(v), np.asarray(v, dtype=np.float32).tobytes())
                    for c, v in zip(doc.clauses, vectors, strict=True)
                ],
            )
        self._index = None

    def list_documents(self) -> list[DocumentMeta]:
        rows = self.conn.execute(
            "SELECT doc_id, title, domain, doc_type, version, effective_date, source_path"
            " FROM documents ORDER BY doc_id"
        ).fetchall()
        return [DocumentMeta(*r) for r in rows]

    def _load_clauses(self, where: str = "", params: tuple = ()) -> list[Clause]:
        rows = self.conn.execute(
            "SELECT doc_id, number, text, heading, parent_number, path, ord, page FROM clauses"
            f" {where} ORDER BY doc_id, ord",
            params,
        ).fetchall()
        return [Clause(d, n, t, h, p, json.loads(pa), o, pg) for d, n, t, h, p, pa, o, pg in rows]

    def index(self) -> SearchIndex:
        if self._index is None:
            titles = dict(self.conn.execute("SELECT doc_id, title FROM documents"))
            idx = SearchIndex(self._load_clauses(), titles)
            for (model,) in self.conn.execute("SELECT DISTINCT model FROM clause_embeddings"):
                matrix = None
                for cid, dim, blob in self.conn.execute(
                    "SELECT clause_id, dim, embedding FROM clause_embeddings WHERE model = ?", (model,)
                ):
                    if matrix is None:
                        matrix = np.zeros((len(idx.clauses), dim), dtype=np.float32)
                    if cid in idx.pos:
                        matrix[idx.pos[cid]] = np.frombuffer(blob, dtype=np.float32)
                if matrix is not None:
                    idx.vectors[model] = matrix
            self._index = idx
        return self._index

    def dense_search(self, query_vec, model, k, doc_ids=None) -> list[Hit]:
        return self.index().dense(query_vec, model, k, doc_ids)

    def sparse_search(self, query, k, doc_ids=None) -> list[Hit]:
        return self.index().sparse(query, k, doc_ids)

    def get_clauses(self, clause_ids: list[str]) -> list[Hit]:
        if not clause_ids:
            return []
        marks = ",".join("?" * len(clause_ids))
        titles = dict(self.conn.execute("SELECT doc_id, title FROM documents"))
        clauses = self._load_clauses(f"WHERE clause_id IN ({marks})", tuple(clause_ids))
        return [Hit(c, titles[c.doc_id], 0.0) for c in clauses]

    # --- диалоги и обратная связь ---

    def create_dialog(self, user_label: str = "") -> str:
        dialog_id = str(uuid.uuid4())
        with self.conn:
            self.conn.execute(
                "INSERT INTO dialogs (dialog_id, user_label) VALUES (?, ?)", (dialog_id, user_label)
            )
        return dialog_id

    def log_user_message(self, dialog_id: str, content: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO messages (dialog_id, role, content) VALUES (?, 'user', ?)", (dialog_id, content)
            )
        return cur.lastrowid

    def log_answer(self, dialog_id: str, answer: Answer, config: dict) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO messages (dialog_id, role, content, rewritten_query, routed_doc_ids,"
                " retrieved, citations, config) VALUES (?, 'assistant', ?, ?, ?, ?, ?, ?)",
                (
                    dialog_id,
                    answer.text,
                    answer.query,
                    json.dumps(answer.routed_doc_ids),
                    json.dumps(
                        [{"clause_id": r.clause.clause_id, "score": r.score} for r in answer.retrieved]
                    ),
                    json.dumps([{"marker": c.marker, "clause_id": c.clause_id} for c in answer.citations]),
                    json.dumps(config),
                ),
            )
        return cur.lastrowid

    def add_feedback(
        self, message_id: int, rating: int, comment: str = "", correct_clause_ids: list[str] | None = None
    ) -> None:
        """Сохраняет оценку. Положительная оценка (или указанные экспертом верные пункты)
        создаёт кандидата в Golden dataset."""
        with self.conn:
            self.conn.execute(
                "INSERT INTO feedback (message_id, rating, comment, correct_clause_ids) VALUES (?, ?, ?, ?)",
                (message_id, rating, comment, json.dumps(correct_clause_ids) if correct_clause_ids else None),
            )
            if rating < 0 and not correct_clause_ids:
                return
            msg = self.conn.execute(
                "SELECT dialog_id, content, citations FROM messages WHERE message_id = ?", (message_id,)
            ).fetchone()
            if msg is None:
                return
            dialog_id, content, citations = msg
            history = self.conn.execute(
                "SELECT role, content FROM messages WHERE dialog_id = ? AND message_id < ?"
                " ORDER BY message_id",
                (dialog_id, message_id),
            ).fetchall()
            if not history or history[-1][0] != "user":
                return
            cited = json.loads(citations or "[]")
            clause_ids = correct_clause_ids or sorted({c["clause_id"] for c in cited})
            doc_ids = sorted({cid.split("#", 1)[0] for cid in clause_ids})
            self.conn.execute(
                "INSERT INTO golden_candidates (question, history, expected_doc_ids, expected_clause_ids,"
                " reference_answer, source_message_id) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    history[-1][1],
                    json.dumps([{"role": r, "content": c} for r, c in history[:-1]], ensure_ascii=False),
                    json.dumps(doc_ids),
                    json.dumps(clause_ids, ensure_ascii=False),
                    content if rating > 0 else "",
                    message_id,
                ),
            )

    def golden_candidates(self, status: str = "approved") -> list[dict]:
        rows = self.conn.execute(
            "SELECT candidate_id, question, history, expected_doc_ids, expected_clause_ids,"
            " reference_answer FROM golden_candidates WHERE status = ? ORDER BY candidate_id",
            (status,),
        ).fetchall()
        return [
            {
                "candidate_id": r[0],
                "question": r[1],
                "history": json.loads(r[2]),
                "expected_doc_ids": json.loads(r[3]),
                "expected_clause_ids": json.loads(r[4]),
                "reference_answer": r[5],
            }
            for r in rows
        ]

    def mark_candidates(self, candidate_ids: list[int], status: str) -> None:
        with self.conn:
            self.conn.executemany(
                "UPDATE golden_candidates SET status = ?, reviewed_at = CURRENT_TIMESTAMP"
                " WHERE candidate_id = ?",
                [(status, cid) for cid in candidate_ids],
            )

    def save_eval_run(
        self,
        run_id: str,
        git_sha: str,
        golden_path: str,
        config: dict,
        metrics: dict,
        per_question: list[dict],
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO eval_runs (run_id, git_sha, golden_path, config, metrics)"
                " VALUES (?, ?, ?, ?, ?)",
                (run_id, git_sha, golden_path, json.dumps(config), json.dumps(metrics)),
            )
            self.conn.executemany(
                "INSERT INTO eval_results (run_id, question_id, metrics, answer, retrieved)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (run_id, q["id"], json.dumps(q["metrics"]), q["answer"], json.dumps(q["retrieved"]))
                    for q in per_question
                ],
            )
