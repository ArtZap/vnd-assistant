import argparse
import json
import os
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


SECRET_KEYS = ("credentials", "password", "key_file")


def cmd_doctor(args) -> None:
    """Проверка настроек и подключения к модели: что включено, найдены ли файлы, отвечает ли API."""
    from vnd_assistant.embeddings import make_embeddings
    from vnd_assistant.llm import make_llm
    from vnd_assistant.models import Turn
    from vnd_assistant.store import make_store

    s = get_settings()
    print("Настройки (.env + переменные окружения):")
    for k, v in s.model_dump().items():
        if v is not None and any(x in k for x in SECRET_KEYS) and k != "gigachat_key_file":
            v = "***"
        print(f"  {k} = {v}")
    if s.llm == "fake" or s.embeddings == "hash":
        print("\n!! Включены заглушки: ответы НЕ от языковой модели (VND_LLM=fake / VND_EMBEDDINGS=hash).")

    ok = True

    def step(title, fn):
        nonlocal ok
        print(f"\n[{title}] ", end="", flush=True)
        try:
            print(fn())
        except Exception as e:  # показываем причину целиком — это и есть цель команды
            ok = False
            print(f"ОШИБКА: {type(e).__name__}: {e}")

    step("база", lambda: f"документов в индексе: {len(make_store(s).list_documents())}")
    llm = None

    def check_llm():
        nonlocal llm
        llm = make_llm(s)
        return f"{llm.name}: " + llm.complete("Отвечай кратко.", [Turn("user", "Скажи «работает».")])[:200]

    step("LLM", check_llm)
    step("эмбеддинги", lambda: (lambda e: f"{e.name}, размерность {e.dim}")(make_embeddings(s)))
    if s.llm == "gigachat" and llm is not None:
        step("модели GigaChat", lambda: ", ".join(m.id_ for m in llm._chat._client.get_models().data))
    print("\nВсё в порядке." if ok else "\nЕсть ошибки — см. выше.")
    if not ok:
        sys.exit(1)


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

    s = sub.add_parser("doctor", help="проверить настройки и подключение к модели")
    s.set_defaults(func=cmd_doctor)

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
    if os.environ.get("VND_DEBUG"):
        args.func(args)
        return
    try:
        args.func(args)
    except Exception as e:
        print(f"\nОШИБКА: {type(e).__name__}: {e}", file=sys.stderr)
        print("Проверьте настройки: vnd doctor. Полный текст ошибки: VND_DEBUG=1 vnd …", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
