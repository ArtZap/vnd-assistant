"""Интеграционные тесты на живой БД. Запускаются, если задан VND_TEST_DATABASE_URL
(в CI — сервис pgvector). БД должна быть пустой: тест применяет миграции."""

import os

import pytest
from conftest import ROOT, SAMPLE_CATALOG

from vnd_assistant.embeddings import HashEmbeddings
from vnd_assistant.llm import FakeLLM
from vnd_assistant.pipeline import ingest

DB_URL = os.environ.get("VND_TEST_DATABASE_URL")
pytestmark = [pytest.mark.postgres, pytest.mark.skipif(not DB_URL, reason="нет VND_TEST_DATABASE_URL")]


@pytest.fixture(scope="module")
def pg_store():
    from vnd_assistant.store.postgres import PostgresStore, migrate

    migrate(DB_URL, ROOT / "db" / "migrations")
    store = PostgresStore(DB_URL)
    ingest(store, HashEmbeddings(), SAMPLE_CATALOG)
    return store


def test_search(pg_store):
    emb = HashEmbeddings()
    dense = pg_store.dense_search(emb.embed_query("залоговый дисконт"), emb.name, 3)
    sparse = pg_store.sparse_search("залоговый дисконт оборудование", 3)
    assert dense and sparse
    assert sparse[0].clause.clause_id == "demo-collateral#2.3"
    only = pg_store.sparse_search("просроченная задолженность", 10, doc_ids=["demo-limits"])
    assert only and all(h.clause.doc_id == "demo-limits" for h in only)


def test_reingest_is_idempotent(pg_store):
    before = pg_store.conn.execute("SELECT count(*) FROM clauses").fetchone()[0]
    ingest(pg_store, HashEmbeddings(), SAMPLE_CATALOG)
    after = pg_store.conn.execute("SELECT count(*) FROM clauses").fetchone()[0]
    assert before == after


def test_feedback_creates_golden_candidate(pg_store):
    from vnd_assistant.config import Settings
    from vnd_assistant.dialog import NoRewriter, NoRouter
    from vnd_assistant.pipeline import Assistant

    a = Assistant(Settings(_env_file=None), pg_store, HashEmbeddings(), FakeLLM(), NoRouter(), NoRewriter())
    dialog = pg_store.create_dialog("test")
    q = "Какой залоговый дисконт для оборудования?"
    pg_store.log_user_message(dialog, q)
    answer = a.answer(q)
    msg_id = pg_store.log_answer(dialog, answer, a.config())
    pg_store.add_feedback(msg_id, 1)
    cands = pg_store.golden_candidates("new")
    assert any(c["question"] == q and c["expected_clause_ids"] for c in cands)
