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
    report = ingest(
        make_store(settings),
        make_embeddings(settings),
        Path(args.catalog),
        settings.max_clause_chars,
        settings.clause_overlap,
    )
    for doc_id, n in report:
        print(f"{doc_id}: {n} пунктов")


def cmd_parse(args) -> None:
    """Отладка парсера: печатает пункты документа без индексации."""
    from vnd_assistant.models import DocumentMeta
    from vnd_assistant.parsing import parse_document

    s = get_settings()
    doc = parse_document(
        Path(args.path),
        DocumentMeta(doc_id="debug", title=Path(args.path).stem),
        s.max_clause_chars,
        s.clause_overlap,
    )
    for c in doc.clauses:
        preview = c.text.replace("\n", " ")[:95]
        print(f"{c.number:>16}  p{c.page or '-':<3} {len(c.text):>5}ch  {preview}")
    print(f"\nвсего пунктов: {len(doc.clauses)}", file=sys.stderr)


def _expected_embeddings_name(s) -> str:
    if s.embeddings == "hash":
        return "hash-512"
    if s.embeddings == "sentence-transformers":
        return f"st:{s.embeddings_model}"
    return f"gigachat:{s.gigachat_embeddings_model}"


def cmd_inspect(args) -> None:
    """Диагностика индекса (без вывода NDA-текстов): размеры пунктов и модели эмбеддингов."""
    from vnd_assistant.store import make_store

    s = get_settings()
    store = make_store(s)
    if not hasattr(store, "index"):
        print("Команда inspect поддерживается для SQLite-хранилища.")
        return
    idx = store.index()
    expected_model = _expected_embeddings_name(s)
    stored_models = sorted(idx.vectors.keys())

    print(f"База: {s.sqlite_path}")
    print(f"Документов: {len(idx.titles)}, пунктов/чанков: {len(idx.clauses)}")
    print(f"Модели эмбеддингов в базе: {stored_models or ['нет']}")
    print(f"Ожидаемая модель из .env:  {expected_model}")
    if idx.clauses and expected_model not in idx.vectors:
        print(
            "\n!! НЕСОВПАДЕНИЕ ЭМБЕДДИНГОВ: dense-поиск сейчас ОТКЛЮЧЁН (работает только BM25).\n"
            "   Запустите переиндексацию: vnd ingest <путь/к/catalog.csv>"
        )

    by_doc: dict[str, list[int]] = {}
    table_rows: dict[str, int] = {}
    for c in idx.clauses:
        by_doc.setdefault(c.doc_id, []).append(len(c.text))
        if " | " in c.text:
            table_rows[c.doc_id] = table_rows.get(c.doc_id, 0) + sum(
                " | " in ln for ln in c.text.splitlines()
            )

    print(f"\n{'doc_id':28} {'чанки':>6} {'med':>6} {'p95':>6} {'max':>7} {'>1500':>6} {'табл.':>6}")
    for doc_id, lens in sorted(by_doc.items()):
        lens_sorted = sorted(lens)
        n = len(lens_sorted)
        med = lens_sorted[n // 2]
        p95 = lens_sorted[min(n - 1, int(n * 0.95))]
        mx = lens_sorted[-1]
        over = sum(x > 1500 for x in lens_sorted)
        trows = table_rows.get(doc_id, 0)
        print(f"{doc_id[:28]:28} {n:>6} {med:>6} {p95:>6} {mx:>7} {over:>6} {trows:>6}")

    longest = sorted(idx.clauses, key=lambda c: len(c.text), reverse=True)[:10]
    if longest:
        print("\nТоп-10 самых длинных пунктов (символы / слова):")
        for c in longest:
            words = len(c.text.split())
            print(f"  {c.clause_id:40} {len(c.text):>7} симв. / {words:>5} слов")


def cmd_find(args) -> None:
    """Точный подстрочный поиск по индексу (для отладки и разметки golden-корзины)."""
    from vnd_assistant.store import make_store

    store = make_store(get_settings())
    if not hasattr(store, "index"):
        print("Команда find поддерживается для SQLite-хранилища.")
        return
    needle = args.query.lower().replace("ё", "е")
    matches = []
    for c in store.index().clauses:
        hay = c.text.lower().replace("ё", "е")
        pos = hay.find(needle)
        if pos != -1:
            start = max(0, pos - 60)
            end = min(len(c.text), pos + len(needle) + 90)
            snippet = c.text[start:end].replace("\n", " ")
            matches.append((c.clause_id, len(c.text), snippet))
    print(f"Найдено в пунктах: {len(matches)}")
    for cid, length, snippet in matches[: args.limit]:
        print(f"  {cid} ({length} симв.): …{snippet}…")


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
    if args.debug:
        print("--- Найденные пункты (контекст для LLM) ---")
        for i, r in enumerate(answer.retrieved, start=1):
            preview = r.clause.text.replace("\n", " ")[:120]
            print(
                f"[{i}] {r.clause.clause_id}  score={r.score:.4f}  "
                f"dense={r.dense_rank or '-'}  sparse={r.sparse_rank or '-'}  ({len(r.clause.text)} симв.)"
            )
            print(f"    {preview}")
        if answer.retrieved and all(r.dense_rank is None for r in answer.retrieved):
            print("!! dense_rank='-' у всех пунктов — проверьте совпадение модели через `vnd inspect`")
        print("--- Ответ ---")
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

    s = sub.add_parser("inspect", help="статистика индекса (размеры пунктов и модели эмбеддингов)")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("find", help="подстрочный поиск по базе (для отладки и разметки корзины)")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_find)

    s = sub.add_parser("ask", help="задать вопрос")
    s.add_argument("question")
    s.add_argument("--json", action="store_true")
    s.add_argument("--debug", action="store_true", help="показать найденные пункты и ранги dense/sparse")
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
