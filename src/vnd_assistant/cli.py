import argparse
import json
import sys
from pathlib import Path

from vnd_assistant.config import get_settings


def cmd_migrate(args) -> None:
    settings = get_settings()
    if settings.store != "postgres":
        print("SQLite: схема создаётся автоматически, миграции не нужны")
        return
    from vnd_assistant.store.postgres import migrate

    applied = migrate(settings.database_url, Path(args.dir))
    print("применены: " + ", ".join(applied) if applied else "схема актуальна")


def cmd_ingest(args) -> None:
    from vnd_assistant.embeddings import make_embeddings
    from vnd_assistant.pipeline import ingest
    from vnd_assistant.store import make_store

    settings = get_settings()
    report = ingest(make_store(settings), make_embeddings(settings), Path(args.catalog))
    for doc_id, n in report:
        print(f"{doc_id}: {n} пунктов")


def cmd_parse(args) -> None:
    """Отладка парсера: печатает пункты документа без индексации."""
    from vnd_assistant.models import DocumentMeta
    from vnd_assistant.parsing import parse_document

    doc = parse_document(Path(args.path), DocumentMeta(doc_id="debug", title=Path(args.path).stem))
    for c in doc.clauses:
        preview = c.text.replace("\n", " ")[:110]
        print(f"{c.number:>14}  p{c.page or '-':<3} {preview}")
    print(f"\nвсего пунктов: {len(doc.clauses)}", file=sys.stderr)


def cmd_ask(args) -> None:
    from vnd_assistant.pipeline import Assistant, answer_to_dict

    answer = Assistant.from_settings(get_settings()).answer(args.question)
    if args.json:
        print(json.dumps(answer_to_dict(answer), ensure_ascii=False, indent=2))
        return
    print(answer.text, "\n")
    by_marker = {i: r for i, r in enumerate(answer.retrieved, start=1)}
    for c in answer.citations:
        r = by_marker[c.marker]
        print(f"[{c.marker}] {r.doc_title}, п. {r.clause.number}")
    if answer.uncited_statements:
        print("\nутверждения без ссылки:", *answer.uncited_statements, sep="\n  - ")


def cmd_eval(args) -> None:
    from vnd_assistant.eval.runner import acceptance_report, compare_runs, load_run, run_eval
    from vnd_assistant.pipeline import Assistant

    run_dir = run_eval(Assistant.from_settings(get_settings()), Path(args.golden), Path(args.out), args.name)
    print(f"прогон: {run_dir}")
    print(json.dumps(load_run(run_dir)["metrics"], ensure_ascii=False, indent=2))
    if args.baseline:
        print(compare_runs(Path(args.baseline), run_dir))
    else:
        print(acceptance_report(load_run(run_dir)["metrics"]))


def cmd_compare(args) -> None:
    from vnd_assistant.eval.runner import compare_runs

    print(compare_runs(Path(args.baseline), Path(args.candidate)))


def cmd_golden_export(args) -> None:
    """Одобренные кандидаты из БД → строки корзины (JSONL)."""
    from vnd_assistant.eval.dataset import GoldenItem, dump_golden, load_golden
    from vnd_assistant.store import make_store

    store = make_store(get_settings())
    out = Path(args.out)
    existing = {i.id for i in load_golden(out)} if out.exists() else set()
    items, ids = [], []
    for c in store.golden_candidates("approved"):
        item_id = f"fb{c['candidate_id']:05d}"
        if item_id in existing:
            continue
        items.append(
            GoldenItem(
                id=item_id,
                question=c["question"],
                history=c["history"],
                expected_doc_ids=c["expected_doc_ids"],
                expected_clause_ids=c["expected_clause_ids"],
                reference_answer=c["reference_answer"],
                source="feedback",
            )
        )
        ids.append(c["candidate_id"])
    dump_golden(items, out)
    store.mark_candidates(ids, "exported")
    print(f"добавлено в {out}: {len(items)}")


def main(argv: list[str] | None = None) -> None:
    # консоль Windows по умолчанию в cp866/cp1251 — без этого print кириллицы может упасть
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="vnd", description="Ассистент по ВНД")
    sub = p.add_subparsers(required=True)

    s = sub.add_parser("migrate", help="применить SQL-миграции (только для PostgreSQL)")
    s.add_argument("--dir", default="db/migrations")
    s.set_defaults(func=cmd_migrate)

    s = sub.add_parser("ingest", help="проиндексировать документы из catalog.csv")
    s.add_argument("catalog")
    s.set_defaults(func=cmd_ingest)

    s = sub.add_parser("parse", help="показать, как парсер разбил документ на пункты")
    s.add_argument("path")
    s.set_defaults(func=cmd_parse)

    s = sub.add_parser("ask", help="задать вопрос")
    s.add_argument("question")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("eval", help="прогнать корзину")
    s.add_argument("--golden", default="data/golden/sample.jsonl")
    s.add_argument("--out", default="results")
    s.add_argument("--name", default="")
    s.add_argument("--baseline", help="папка прогона для сравнения")
    s.set_defaults(func=cmd_eval)

    s = sub.add_parser("compare", help="сравнить два прогона")
    s.add_argument("baseline")
    s.add_argument("candidate")
    s.set_defaults(func=cmd_compare)

    s = sub.add_parser("golden-export", help="одобренные кандидаты из базы → корзина")
    s.add_argument("--out", default="data/golden/feedback.jsonl")
    s.set_defaults(func=cmd_golden_export)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
