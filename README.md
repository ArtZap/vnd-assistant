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
| Хранилище: **SQLite** — один файл, ничего не нужно устанавливать; PostgreSQL + pgvector — опционально, когда будет сервер | `src/vnd_assistant/store/`, `db/migrations/` |
| Гибридный поиск dense + BM25 (с русским стеммингом) со слиянием RRF и фильтром по документам | `retrieval.py`, `store/index.py` |
| Генерация ответа со ссылками `[n]` и проверка: утверждения без ссылки, ссылки в никуда | `generation.py` |
| Точки расширения: роутер по документам, переписывание вопроса по контексту | `dialog.py` |
| Корзина вопросов (формат + валидация), метрики, прогон, сравнение с baseline, критерии приёмки | `eval/`, `data/golden/` |
| Журнал диалогов, оценки 👍/👎 → кандидаты в Golden dataset → выгрузка в корзину | `store/`, `vnd golden-export` |
| Чат на Gradio | `app/gradio_app.py` |
| CI: линтер, тесты (Linux + Windows, Python 3.10), прогон корзины | `.github/workflows/ci.yml` |

Демо-корпус в `data/sample/` — **вымышленные** документы для тестов и CI.
Реальный корпус (обезличенные ВНД, документы Банка России, ГОСТы) кладётся в `data/raw/`,
который в git не попадает.

## Что нужно для запуска

Только **Python 3.10+** и пакеты из pip. Не нужны: PostgreSQL, Docker, права администратора.
Все данные лежат в файле `var/vnd.sqlite3` (создаётся сам).

## Быстрый старт

### 1. Окружение

Windows (PowerShell или cmd):

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev,gigachat,ui]"
```

Linux / macOS:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,gigachat,ui]"
```

Если pip ходит через корпоративное зеркало, добавьте `--index-url <адрес зеркала>` или
настройте его один раз: `pip config set global.index-url <адрес зеркала>`.

### 2. Проверка без API (заглушки вместо GigaChat)

```bash
pytest -q
vnd ingest data/sample/catalog.csv
vnd ask "Какой залоговый дисконт для оборудования?"
vnd eval --name smoke
python app/gradio_app.py                      # http://127.0.0.1:7860
```

По умолчанию стоят заглушки (`VND_LLM=fake`, `VND_EMBEDDINGS=hash`): так проверяется,
что всё запускается. Качество на них не меряется.

### 3. С GigaChat

```bash
pip install -e ".[gigachat]"
```

Создайте `.env` по образцу `.env.example`, затем проверьте подключение:

```bash
vnd doctor          # покажет настройки, ответит ли модель и какие модели доступны
vnd ingest data/sample/catalog.csv            # после смены эмбеддингов — переиндексировать
vnd eval --name baseline
python app/gradio_app.py
```

**По клиентскому сертификату (mTLS)** — как во внутренних проектах Сбера. Положите сертификаты
в папку `certs/` в корне проекта (она в `.gitignore` и в git не попадёт) и пропишите в `.env`:

```
VND_LLM=gigachat
VND_EMBEDDINGS=gigachat
VND_GIGACHAT_BASE_URL=<адрес API, тот же, что в рабочих проектах>
VND_GIGACHAT_CERT_FILE=certs/published_pem.txt
VND_GIGACHAT_KEY_FILE=certs/<имя>-CLIENT.key
VND_GIGACHAT_CA_BUNDLE=certs/chain_pem.txt
VND_GIGACHAT_SCOPE=GIGACHAT_API_CORP
```

Ключ авторизации (`VND_GIGACHAT_CREDENTIALS`) в этом случае не нужен. Если в рабочем проекте
адрес API нигде не задан, значит, там используется адрес по умолчанию из его версии SDK.
Узнать его можно в окружении того проекта:
`python -c "from gigachat.settings import BASE_URL; print(BASE_URL)"`.

**По ключу авторизации:** `VND_GIGACHAT_CREDENTIALS=<ключ>` и, при ошибке SSL, путь к
сертификату Минцифры в `VND_GIGACHAT_CA_BUNDLE`.

## Если что-то не запускается

| Симптом | Что делать |
|---|---|
| `vnd` не найдена | активируйте окружение (`.venv\Scripts\activate`) или вызывайте `python -m vnd_assistant.cli …` |
| Кракозябры или `UnicodeEncodeError` в консоли Windows | `chcp 65001` перед запуском |
| Ответы похожи на куски текста из документов | включены заглушки (`VND_LLM=fake`); подключите GigaChat, проверьте `vnd doctor` |
| Ошибка SSL при обращении к GigaChat | проверьте `VND_GIGACHAT_CA_BUNDLE` (для mTLS — `certs/chain_pem.txt`, для ключа — сертификат Минцифры) |
| `certificate required` / `tlsv13 alert certificate required` | сервер ждёт клиентский сертификат: задайте `VND_GIGACHAT_CERT_FILE` и `VND_GIGACHAT_KEY_FILE` |
| `KEY_VALUES_MISMATCH` / `PEM lib` | ключ не от этого сертификата или файлы перепутаны местами (CERT — `published_pem.txt`, KEY — `*.key`) |
| Gradio: `When localhost is not accessible…` | приложение уже исключает localhost из прокси; если ошибка осталась — `set NO_PROXY=localhost,127.0.0.1` |
| Gradio 4.44: `argument of type 'bool' is not iterable` | известная несовместимость с новым pydantic: `pip install "pydantic<2.11"` или обновите Gradio |
| Нельзя скачать модель с Hugging Face | используйте `VND_EMBEDDINGS=gigachat` или укажите путь к заранее скопированной модели в `VND_EMBEDDINGS_MODEL` |

## PostgreSQL (опционально)

Когда появится сервер (например, VM в cloud.ru):

```bash
pip install -e ".[postgres]"
export VND_STORE=postgres VND_DATABASE_URL=postgresql://user:pass@host:5432/vnd
vnd migrate
vnd ingest data/sample/catalog.csv
```

Код и команды те же; оба хранилища проходят одни и те же тесты (`tests/test_stores.py`).

## Команды

| Команда | Что делает |
|---|---|
| `vnd migrate` | только для PostgreSQL: применяет `db/migrations/*.sql` (для SQLite схема создаётся сама) |
| `vnd parse FILE` | показывает, как документ разбит на пункты — первым делом при добавлении нового формата |
| `vnd ingest CATALOG.csv` | индексирует документы из каталога (повторный запуск перезаписывает документ) |
| `vnd ask "вопрос" [--json]` | один вопрос с выводом ссылок |
| `vnd eval [--golden F] [--name N] [--baseline DIR]` | прогон корзины → `results/<дата>-<name>/` (+ таблица `eval_runs` в базе) |
| `vnd compare BASE CAND` | таблица изменений метрик и проверка критериев приёмки |
| `vnd golden-export` | одобренные кандидаты из базы → `data/golden/feedback.jsonl` |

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
