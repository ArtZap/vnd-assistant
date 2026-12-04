"""Метрики поиска и ответов. Определения — в docs/metrics.md."""

from statistics import mean

from vnd_assistant.eval.dataset import GoldenItem
from vnd_assistant.generation import NO_ANSWER, split_statements
from vnd_assistant.models import Answer


def base_clause_id(clause_id: str) -> str:
    """Убирает суффикс субчанка (~ч2), чтобы разбиение длинного пункта совпадало с эталоном."""
    return clause_id.split("~ч", 1)[0]


def clause_matches(cited: str, expected: str) -> bool:
    """Совпадение с учётом иерархии: ссылка на 3.2 засчитывается для эталона 3.2.1 и наоборот."""
    c_doc, _, c_num = base_clause_id(cited).partition("#")
    e_doc, _, e_num = base_clause_id(expected).partition("#")
    if c_doc != e_doc:
        return False
    return c_num == e_num or c_num.startswith(e_num + ".") or e_num.startswith(c_num + ".")


def question_metrics(item: GoldenItem, answer: Answer) -> dict:
    retrieved = [r.clause.clause_id for r in answer.retrieved]
    retrieved_docs = [r.clause.doc_id for r in answer.retrieved]
    expected = set(item.expected_clause_ids)
    expected_docs = set(item.expected_doc_ids)
    cited = [c.clause_id for c in answer.citations]
    statements = max(len(split_statements(answer.text)), 1)
    is_no_answer = answer.text.strip() == NO_ANSWER

    m: dict = {
        "answerable": item.answerable,
        "citation_defects": len(answer.uncited_statements) + len(answer.invalid_markers),
        "citation_coverage": 1.0 if is_no_answer else 1 - len(answer.uncited_statements) / statements,
    }
    if answer.routed_doc_ids is not None:
        m["router_hit"] = bool(expected_docs & set(answer.routed_doc_ids))

    if not item.answerable:
        m["correct_refusal"] = is_no_answer
        return m

    expected_base = {base_clause_id(e) for e in expected}
    retrieved_base = [base_clause_id(cid) for cid in retrieved]
    ranks = [i for i, cid in enumerate(retrieved_base, start=1) if cid in expected_base]
    m.update(
        doc_hit_at_1=bool(retrieved_docs) and retrieved_docs[0] in expected_docs,
        clause_hit_at_k=bool(ranks),
        clause_recall_at_k=len(expected_base & set(retrieved_base)) / len(expected_base),
        mrr=1 / ranks[0] if ranks else 0.0,
        foreign_doc_share=(
            sum(d not in expected_docs for d in retrieved_docs) / len(retrieved_docs)
            if retrieved_docs
            else 1.0
        ),
        cited_precision=(
            sum(any(clause_matches(c, e) for e in expected) for c in cited) / len(cited) if cited else 0.0
        ),
        answer_from_correct_clauses=bool(cited)
        and all(any(clause_matches(c, e) for e in expected) for c in cited),
        answered=not is_no_answer,
    )
    return m


def aggregate(per_question: list[dict]) -> dict:
    answerable = [q for q in per_question if q["answerable"]]
    unanswerable = [q for q in per_question if not q["answerable"]]

    def avg(rows, key):
        vals = [float(r[key]) for r in rows if key in r]
        return round(mean(vals), 4) if vals else None

    out = {
        "n_questions": len(per_question),
        "n_answerable": len(answerable),
        "doc_hit_at_1": avg(answerable, "doc_hit_at_1"),
        "router_hit": avg(per_question, "router_hit"),
        "clause_hit_at_k": avg(answerable, "clause_hit_at_k"),
        "clause_recall_at_k": avg(answerable, "clause_recall_at_k"),
        "mrr": avg(answerable, "mrr"),
        "foreign_doc_share": avg(answerable, "foreign_doc_share"),
        "answer_from_correct_clauses": avg(answerable, "answer_from_correct_clauses"),
        "cited_precision": avg(answerable, "cited_precision"),
        "citation_coverage": avg(per_question, "citation_coverage"),
        "citation_defects_total": sum(q["citation_defects"] for q in per_question),
        "correct_refusal": avg(unanswerable, "correct_refusal"),
    }
    return out


# Критерии приёмки из заявки. Прирост по answer_from_correct_clauses считается
# относительно baseline-прогона (vnd compare).
ACCEPTANCE = {
    "doc_hit_at_1": 0.90,
    "answer_from_correct_clauses_gain_pp": 20.0,
    "citation_defects_total": 0,
}
