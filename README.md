# vnd-assistant

AI-помощник риск-менеджера по внутренним нормативным документам (ВНД).
Проект ВШПИ МФТИ × СБЕР, трайб «Риски КИБ».

Ассистент отвечает на вопрос по корпусу ВНД, на каждое утверждение даёт ссылку на пункт
документа, определяет, к какому документу относится вопрос, и учитывает предыдущие реплики
диалога. Каждый механизм включается только после замера на корзине вопросов относительно
baseline.

## Что уже есть (baseline)

| Компонент | Где |
|---|---|
| Разбор PDF / DOCX / TXT на пункты с номерами (3.2.1), путём заголовков и страницей; автонумерация Word, таблицы, колонтитулы | `src/vnd_assistant/parsing/` |
| Хранилище: PostgreSQL + pgvector (полнотекст `russian` + векторы нескольких моделей) или JSON в памяти | `db/migrations/`, `src/vnd_assistant/store/` |
| Гибридный поиск dense + sparse со слиянием RRF и фильтром по документам | `retrieval.py` |
| Генерация ответа со ссылками `[n]` и проверка: утверждения без ссылки, ссылки в никуда | `generation.py` |
| Точки расширения: роутер по документам, переписывание вопроса по контексту | `dialog.py` |
| Корзина вопросов (формат + валидация), метрики, прогон, сравнение с baseline, критерии приёмки | `eval/`, `data/golden/` |
| Журнал диалогов, оценки 👍/👎 → кандидаты в Golden dataset → выгрузка в корзину | `store/postgres.py`, `vnd golden-export` |
| Чат на Streamlit | `app/streamlit_app.py` |
| Docker Compose, CI (линтер, тесты на живом Postgres, smoke-прогон корзины) | `docker-compose.yml`, `.github/workflows/ci.yml` |

Демо-корпус в `data/sample/` — **вымышленные** документы для тестов и CI.
Реальный корпус (обезличенные ВНД, документы Банка России, ГОСТы) кладётся в `data/raw/`,
который в git не попадает.

## Быстрый старт

Без БД и без API — проверить, что всё работает:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
vnd ingest data/sample/catalog.csv          # индекс в .cache/index.json
vnd ask "Какой залоговый дисконт для оборудования?"
vnd eval --name baseline
```

С PostgreSQL и GigaChat:

```bash
cp .env.example .env                         # вписать VND_GIGACHAT_CREDENTIALS
make install
make up                                      # Postgres + pgvector в Docker, миграции
vnd ingest data/sample/catalog.csv
vnd eval --name baseline
make app                                     # http://localhost:8501
```

Целиком в Docker: `docker compose up --build`.

## Команды

| Команда | Что делает |
|---|---|
| `vnd migrate` | применяет `db/migrations/*.sql` (идемпотентно) |
| `vnd parse FILE` | показывает, как документ разбит на пункты — первым делом при добавлении нового формата |
| `vnd ingest CATALOG.csv` | индексирует документы из каталога (повторный запуск перезаписывает документ) |
| `vnd ask "вопрос" [--json]` | один вопрос с выводом ссылок |
| `vnd eval [--golden F] [--name N] [--baseline DIR]` | прогон корзины → `results/<дата>-<name>/` (+ таблица `eval_runs` в БД) |
| `vnd compare BASE CAND` | таблица изменений метрик и проверка критериев приёмки |
| `vnd golden-export` | одобренные кандидаты из БД → `data/golden/feedback.jsonl` |

## Как добавлять документы

Рядом с файлами кладётся `catalog.csv`:

```csv
doc_id,title,domain,doc_type,version,effective_date,path
cbr-590p,Положение Банка России № 590-П,credit_risk,положение,,2017-06-28,cbr_590p.pdf
```

`doc_id` — постоянный идентификатор: на него ссылается корзина (`cbr-590p#3.2.1`).
Не меняйте его при обновлении редакции; для новой редакции заведите новый `doc_id`.

## Правило работы с изменениями

1. Спека в `docs/specs/` (шаблон `000-template.md`): гипотеза, что меняем, какой метрикой проверяем.
2. Реализация за флагом (`VND_ROUTER`, `VND_REWRITER`, …), по умолчанию выключена.
3. `vnd eval --name <фича> --baseline results/<baseline>` на реальной модели — таблица в PR.
4. Включаем по умолчанию, только если метрики выросли и критерии приёмки не просели.

## Документация

- [docs/architecture.md](docs/architecture.md) — устройство пайплайна и схемы БД
- [docs/metrics.md](docs/metrics.md) — определения метрик и критерии приёмки
- [docs/golden_dataset.md](docs/golden_dataset.md) — формат корзины и правила разметки
- [docs/specs/](docs/specs/) — спеки этапов: baseline, маршрутизация, контекст диалога, пополнение корзины
