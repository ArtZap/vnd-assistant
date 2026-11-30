"""Одинаковые проверки для обоих хранилищ. SQLite проверяется всегда (во временном файле);
PostgreSQL — только если задан VND_TEST_DATABASE_URL (в CI — сервис pgvector)."""

import os

import pytest
from conftest import ROOT, SAMPLE_CATALOG, make_assistant

from vnd_assistant.embeddings import HashEmbeddings
from vnd_assistant.pipeline import ingest
from vnd_assistant.store import SqliteStore

PG_URL = os.environ.get("VND_TEST_DATABASE_URL")


@pytest.fixture(
    scope="module",
    params=[
        "sqlite",
        pytest.param("postgres", marks=pytest.mark.skipif(not PG_URL, reason="нет VND_TEST_DATABASE_URL")),
    ],
)
def store(request, tmp_path_factory):
    if request.param == "sqlite":
        s = SqliteStore(tmp_path_factory.mktemp("db") / "vnd.sqlite3")
    else:
        from vnd_assistant.store.postgres import PostgresStore, migrate

        migrate(PG_URL, ROOT / "db" / "migrations")
        s = PostgresStore(PG_URL)
    ingest(s, HashEmbeddings(), SAMPLE_CATALOG)
    return s


def count_clauses(store) -> int:
    return store.conn.execute("SELECT count(*) FROM clauses").fetchone()[0]


def test_search(store):
    emb = HashEmbeddings()
    assert store.dense_search(emb.embed_query("залоговый дисконт"), emb.name, 3)
    sparse = store.sparse_search("залоговый дисконт оборудование", 3)
    assert sparse[0].clause.clause_id == "demo-collateral#2.3"
    only = store.sparse_search("просроченная задолженность", 10, doc_ids=["demo-limits"])
    assert only and all(h.clause.doc_id == "demo-limits" for h in only)


def test_reingest_is_idempotent(store):
    before = count_clauses(store)
    ingest(store, HashEmbeddings(), SAMPLE_CATALOG)
    assert count_clauses(store) == before
    assert store.sparse_search("залоговый дисконт", 1)


def test_feedback_creates_golden_candidate(store):
    a = make_assistant(store)
    dialog = store.create_dialog("test")
    q = "Какой залоговый дисконт для оборудования?"
    store.log_user_message(dialog, q)
    msg_id = store.log_answer(dialog, a.answer(q), a.config())
    store.add_feedback(msg_id, 1)
    cands = [c for c in store.golden_candidates("new") if c["question"] == q]
    assert cands and cands[0]["expected_clause_ids"]
    store.mark_candidates([cands[0]["candidate_id"]], "approved")
    assert any(c["question"] == q for c in store.golden_candidates("approved"))


def test_sqlite_persists_between_connections(tmp_path):
    path = tmp_path / "vnd.sqlite3"
    ingest(SqliteStore(path), HashEmbeddings(), SAMPLE_CATALOG)
    reopened = SqliteStore(path)
    assert len(reopened.list_documents()) == 3
    assert reopened.sparse_search("лимит группы связанных заемщиков", 1)[0].clause.doc_id == "demo-limits"
