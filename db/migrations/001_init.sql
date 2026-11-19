-- Базовая схема ассистента по ВНД.
-- Корпус: documents → clauses → clause_embeddings (несколько моделей эмбеддингов
-- параллельно, чтобы сравнивать их на корзине без переиндексации).
-- Эксплуатация: dialogs → messages → feedback → golden_candidates.
-- Замеры: eval_runs → eval_results.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    doc_id          text PRIMARY KEY,
    title           text        NOT NULL,
    domain          text        NOT NULL DEFAULT '',
    doc_type        text        NOT NULL DEFAULT '',
    version         text        NOT NULL DEFAULT '',
    effective_date  text        NOT NULL DEFAULT '',
    source_path     text        NOT NULL DEFAULT '',
    ingested_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX documents_domain_idx ON documents (domain);

CREATE TABLE clauses (
    clause_id      text PRIMARY KEY,                -- "{doc_id}#{number}"
    doc_id         text NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    number         text NOT NULL,                   -- "3.2.1", "прил.1/2.3", "преамбула"
    parent_number  text,
    heading        text NOT NULL DEFAULT '',
    path           text[] NOT NULL DEFAULT '{}',    -- цепочка заголовков-предков
    text           text NOT NULL,
    ord            integer NOT NULL,                -- порядок в документе
    page           integer,
    tsv            tsvector GENERATED ALWAYS AS (
                       setweight(to_tsvector('russian', heading), 'B') ||
                       setweight(to_tsvector('russian', text), 'A')
                   ) STORED
);
CREATE INDEX clauses_doc_idx ON clauses (doc_id, ord);
CREATE INDEX clauses_tsv_idx ON clauses USING gin (tsv);

-- Размерность не фиксирована в колонке, чтобы хранить векторы разных моделей.
-- Для корпуса в тысячи пунктов точный перебор быстрый; когда понадобится ANN,
-- создаётся частичный индекс на конкретную модель, например:
--   CREATE INDEX ON clause_embeddings USING hnsw ((embedding::vector(1024)) vector_cosine_ops)
--   WHERE model = 'gigachat';
CREATE TABLE clause_embeddings (
    clause_id  text NOT NULL REFERENCES clauses (clause_id) ON DELETE CASCADE,
    model      text NOT NULL,
    embedding  vector NOT NULL,
    PRIMARY KEY (clause_id, model)
);

CREATE TABLE dialogs (
    dialog_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_label  text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE messages (
    message_id       bigserial PRIMARY KEY,
    dialog_id        uuid NOT NULL REFERENCES dialogs (dialog_id) ON DELETE CASCADE,
    role             text NOT NULL CHECK (role IN ('user', 'assistant')),
    content          text NOT NULL,
    rewritten_query  text,                          -- вопрос после учёта контекста диалога
    routed_doc_ids   text[],                        -- куда направил роутер (NULL = весь корпус)
    retrieved        jsonb,                         -- [{clause_id, score}]
    citations        jsonb,                         -- [{marker, clause_id}]
    config           jsonb,                         -- версия пайплайна/моделей
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_dialog_idx ON messages (dialog_id, message_id);

CREATE TABLE feedback (
    feedback_id        bigserial PRIMARY KEY,
    message_id         bigint NOT NULL REFERENCES messages (message_id) ON DELETE CASCADE,
    rating             smallint NOT NULL CHECK (rating IN (-1, 1)),
    comment            text NOT NULL DEFAULT '',
    correct_clause_ids text[],                      -- если эксперт указал верные пункты
    created_at         timestamptz NOT NULL DEFAULT now()
);

-- Кандидаты в Golden dataset (цель 5): ответы с положительной оценкой попадают сюда,
-- после проверки экспертом выгружаются в data/golden/*.jsonl (источник истины для CI).
CREATE TABLE golden_candidates (
    candidate_id        bigserial PRIMARY KEY,
    question            text NOT NULL,
    history             jsonb NOT NULL DEFAULT '[]',
    expected_doc_ids    text[] NOT NULL DEFAULT '{}',
    expected_clause_ids text[] NOT NULL DEFAULT '{}',
    reference_answer    text NOT NULL DEFAULT '',
    source_message_id   bigint REFERENCES messages (message_id) ON DELETE SET NULL,
    status              text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'approved', 'rejected', 'exported')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    reviewed_at         timestamptz
);

CREATE TABLE eval_runs (
    run_id      text PRIMARY KEY,
    git_sha     text NOT NULL DEFAULT '',
    golden_path text NOT NULL DEFAULT '',
    config      jsonb NOT NULL,
    metrics     jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE eval_results (
    run_id       text NOT NULL REFERENCES eval_runs (run_id) ON DELETE CASCADE,
    question_id  text NOT NULL,
    metrics      jsonb NOT NULL,
    answer       text NOT NULL,
    retrieved    jsonb NOT NULL,
    PRIMARY KEY (run_id, question_id)
);
