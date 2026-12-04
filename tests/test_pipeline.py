import json

from conftest import SAMPLE_GOLDEN

from vnd_assistant.eval.dataset import load_golden
from vnd_assistant.eval.metrics import clause_matches
from vnd_assistant.eval.runner import compare_runs, run_eval
from vnd_assistant.generation import NO_ANSWER, check_citations
from vnd_assistant.models import Clause, RetrievedClause


def test_sample_corpus_indexed(sample_store):
    docs = {d.doc_id for d in sample_store.list_documents()}
    assert docs == {"demo-credit-risk", "demo-collateral", "demo-limits"}


def test_golden_references_existing_clauses(sample_store):
    for item in load_golden(SAMPLE_GOLDEN):
        found = {h.clause.clause_id for h in sample_store.get_clauses(item.expected_clause_ids)}
        assert found == set(item.expected_clause_ids), item.id


def test_retrieval_respects_doc_filter(assistant):
    hits = assistant.retriever.search("просрочка платежа", 5, doc_ids=["demo-limits"])
    assert hits and all(h.clause.doc_id == "demo-limits" for h in hits)


def test_answer_has_citations(assistant):
    answer = assistant.answer("Какой залоговый дисконт для недвижимости?")
    assert answer.citations
    assert not answer.uncited_statements
    assert not answer.invalid_markers


def _rc(cid: str) -> RetrievedClause:
    doc, num = cid.split("#")
    return RetrievedClause(Clause(doc, num, "текст"), "Док", 1.0)


def test_check_citations_finds_defects():
    retrieved = [_rc("a#1"), _rc("a#2")]
    cits, uncited, invalid = check_citations(
        "Первое утверждение [1]. Второе без ссылки. Третье [5].", retrieved
    )
    assert [c.clause_id for c in cits] == ["a#1"]
    assert uncited == ["Второе без ссылки."]
    assert invalid == [5]
    assert check_citations(NO_ANSWER, retrieved)[1] == []


def test_clause_matches_hierarchy():
    assert clause_matches("d#3.2", "d#3.2.1")
    assert clause_matches("d#3.2.1", "d#3.2")
    assert clause_matches("d#3.2~ч2", "d#3.2")
    assert clause_matches("d#3.2~ч2", "d#3.2.1")
    assert not clause_matches("d#3.2", "d#3.21")
    assert not clause_matches("e#3.2", "d#3.2")


def test_missing_embedding_model_warns_stderr(sample_store, capsys):
    import numpy as np

    hits = sample_store.dense_search(np.zeros(512, dtype=np.float32), "st:missing-model", 3)
    assert hits == []
    assert "нет эмбеддингов" in capsys.readouterr().err


def test_eval_run_and_compare(assistant, tmp_path):
    run = run_eval(assistant, SAMPLE_GOLDEN, tmp_path, "test")
    metrics = json.loads((run / "metrics.json").read_text())["metrics"]
    assert metrics["n_questions"] == len(load_golden(SAMPLE_GOLDEN))
    assert 0 <= metrics["doc_hit_at_1"] <= 1
    assert "прирост" in compare_runs(run, run)
