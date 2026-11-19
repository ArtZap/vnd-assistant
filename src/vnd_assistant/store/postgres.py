"""PostgreSQL + pgvector: корпус, гибридный поиск, журнал диалогов и обратная связь."""

import json
from pathlib import Path

import numpy as np

from vnd_assistant.models import Answer, Clause, DocumentMeta, ParsedDocument
from vnd_assistant.store.base import Hit

MIGRATIONS_DIR = Path("db/migrations")  # запускать из корня репозитория

CLAUSE_COLS = "c.doc_id, c.number, c.text, c.heading, c.parent_number, c.path, c.ord, c.page, d.title"


def _vec(v: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in np.asarray(v).tolist()) + "]"


def _row_to_hit(row, score: float) -> Hit:
    doc_id, number, text, heading, parent, path, ord_, page, title = row
    clause = Clause(doc_id, number, text, heading, parent, list(path or []), ord_, page)
    return Hit(clause, title, float(score))


def migrate(database_url: str, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    import psycopg

    applied = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)
    return applied


class PostgresStore:
    def __init__(self, database_url: str):
        import psycopg

        self.conn = psycopg.connect(database_url, autocommit=True)

    def upsert_document(self, doc: ParsedDocument, vectors: np.ndarray, model: str) -> None:
        m = doc.meta
        with self.conn.transaction():
            self.conn.execute("DELETE FROM documents WHERE doc_id = %s", (m.doc_id,))
            self.conn.execute(
                "INSERT INTO documents (doc_id, title, domain, doc_type, version, effective_date,"
                " source_path) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (m.doc_id, m.title, m.domain, m.doc_type, m.version, m.effective_date, m.source_path),
            )
            with self.conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO clauses (clause_id, doc_id, number, parent_number, heading, path,"
                    " text, ord, page) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            c.clause_id,
                            c.doc_id,
                            c.number,
                            c.parent_number,
                            c.heading,
                            c.path,
                            c.text,
                            c.order,
                            c.page,
                        )
                        for c in doc.clauses
                    ],
                )
                cur.executemany(
                    "INSERT INTO clause_embeddings (clause_id, model, embedding) VALUES (%s, %s, %s::vector)",
                    [(c.clause_id, model, _vec(v)) for c, v in zip(doc.clauses, vectors, strict=True)],
                )

    def list_documents(self) -> list[DocumentMeta]:
        rows = self.conn.execute(
            "SELECT doc_id, title, domain, doc_type, version, effective_date, source_path"
            " FROM documents ORDER BY doc_id"
        ).fetchall()
        return [DocumentMeta(*r) for r in rows]

    def dense_search(self, query_vec, model, k, doc_ids=None) -> list[Hit]:
        q = _vec(query_vec)
        rows = self.conn.execute(
            f"SELECT {CLAUSE_COLS}, 1 - (e.embedding <=> %(q)s::vector) AS score"
            " FROM clause_embeddings e"
            " JOIN clauses c ON c.clause_id = e.clause_id"
            " JOIN documents d ON d.doc_id = c.doc_id"
            " WHERE e.model = %(model)s"
            "   AND (%(docs)s::text[] IS NULL OR c.doc_id = ANY(%(docs)s::text[]))"
            " ORDER BY e.embedding <=> %(q)s::vector LIMIT %(k)s",
            {"q": q, "model": model, "docs": doc_ids, "k": k},
        ).fetchall()
        return [_row_to_hit(r[:-1], r[-1]) for r in rows]

    def sparse_search(self, query, k, doc_ids=None) -> list[Hit]:
        # plainto_tsquery даёт AND всех слов — для длинных вопросов это почти пустой
        # результат, поэтому заменяем на OR и ранжируем по ts_rank
        # (ts_rank_cd на OR-запросах почти не различает пункты).
        rows = self.conn.execute(
            f"SELECT {CLAUSE_COLS}, ts_rank(c.tsv, q) AS score"
            " FROM clauses c JOIN documents d ON d.doc_id = c.doc_id,"
            " CAST(replace(plainto_tsquery('russian', %(query)s)::text, '&', '|') AS tsquery) q"
            " WHERE c.tsv @@ q"
            "   AND (%(docs)s::text[] IS NULL OR c.doc_id = ANY(%(docs)s::text[]))"
            " ORDER BY score DESC LIMIT %(k)s",
            {"query": query, "docs": doc_ids, "k": k},
        ).fetchall()
        return [_row_to_hit(r[:-1], r[-1]) for r in rows]

    def get_clauses(self, clause_ids: list[str]) -> list[Hit]:
        rows = self.conn.execute(
            f"SELECT {CLAUSE_COLS} FROM clauses c JOIN documents d ON d.doc_id = c.doc_id"
            " WHERE c.clause_id = ANY(%s) ORDER BY c.doc_id, c.ord",
            (clause_ids,),
        ).fetchall()
        return [_row_to_hit(r, 0.0) for r in rows]

    # --- диалоги и обратная связь ---

    def create_dialog(self, user_label: str = "") -> str:
        row = self.conn.execute(
            "INSERT INTO dialogs (user_label) VALUES (%s) RETURNING dialog_id", (user_label,)
        ).fetchone()
        return str(row[0])

    def log_user_message(self, dialog_id: str, content: str) -> int:
        row = self.conn.execute(
            "INSERT INTO messages (dialog_id, role, content) VALUES (%s, 'user', %s) RETURNING message_id",
            (dialog_id, content),
        ).fetchone()
        return row[0]

    def log_answer(self, dialog_id: str, answer: Answer, config: dict) -> int:
        row = self.conn.execute(
            "INSERT INTO messages (dialog_id, role, content, rewritten_query, routed_doc_ids,"
            " retrieved, citations, config) VALUES (%s, 'assistant', %s, %s, %s, %s, %s, %s)"
            " RETURNING message_id",
            (
                dialog_id,
                answer.text,
                answer.query,
                answer.routed_doc_ids,
                json.dumps([{"clause_id": r.clause.clause_id, "score": r.score} for r in answer.retrieved]),
                json.dumps([{"marker": c.marker, "clause_id": c.clause_id} for c in answer.citations]),
                json.dumps(config),
            ),
        ).fetchone()
        return row[0]

    def add_feedback(
        self,
        message_id: int,
        rating: int,
        comment: str = "",
        correct_clause_ids: list[str] | None = None,
    ) -> None:
        """Сохраняет оценку. Положительная оценка (или указанные экспертом верные пункты)
        создаёт кандидата в Golden dataset."""
        with self.conn.transaction():
            self.conn.execute(
                "INSERT INTO feedback (message_id, rating, comment, correct_clause_ids)"
                " VALUES (%s, %s, %s, %s)",
                (message_id, rating, comment, correct_clause_ids),
            )
            if rating < 0 and not correct_clause_ids:
                return
            msg = self.conn.execute(
                "SELECT dialog_id, content, citations FROM messages WHERE message_id = %s",
                (message_id,),
            ).fetchone()
            if msg is None:
                return
            dialog_id, content, citations = msg
            history = self.conn.execute(
                "SELECT role, content FROM messages WHERE dialog_id = %s AND message_id < %s"
                " ORDER BY message_id",
                (dialog_id, message_id),
            ).fetchall()
            if not history or history[-1][0] != "user":
                return
            question = history[-1][1]
            clause_ids = correct_clause_ids or sorted({c["clause_id"] for c in (citations or [])})
            doc_ids = sorted({cid.split("#", 1)[0] for cid in clause_ids})
            self.conn.execute(
                "INSERT INTO golden_candidates (question, history, expected_doc_ids,"
                " expected_clause_ids, reference_answer, source_message_id)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    question,
                    json.dumps([{"role": r, "content": c} for r, c in history[:-1]], ensure_ascii=False),
                    doc_ids,
                    clause_ids,
                    content if rating > 0 else "",
                    message_id,
                ),
            )

    def golden_candidates(self, status: str = "approved") -> list[dict]:
        rows = self.conn.execute(
            "SELECT candidate_id, question, history, expected_doc_ids, expected_clause_ids,"
            " reference_answer FROM golden_candidates WHERE status = %s ORDER BY candidate_id",
            (status,),
        ).fetchall()
        return [
            {
                "candidate_id": r[0],
                "question": r[1],
                "history": r[2],
                "expected_doc_ids": r[3],
                "expected_clause_ids": r[4],
                "reference_answer": r[5],
            }
            for r in rows
        ]

    def mark_candidates(self, candidate_ids: list[int], status: str) -> None:
        self.conn.execute(
            "UPDATE golden_candidates SET status = %s, reviewed_at = now() WHERE candidate_id = ANY(%s)",
            (status, candidate_ids),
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
        with self.conn.transaction():
            self.conn.execute(
                "INSERT INTO eval_runs (run_id, git_sha, golden_path, config, metrics)"
                " VALUES (%s, %s, %s, %s, %s)",
                (run_id, git_sha, golden_path, json.dumps(config), json.dumps(metrics)),
            )
            with self.conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO eval_results (run_id, question_id, metrics, answer, retrieved)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    [
                        (run_id, q["id"], json.dumps(q["metrics"]), q["answer"], json.dumps(q["retrieved"]))
                        for q in per_question
                    ],
                )
