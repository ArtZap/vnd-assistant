# Для Linux/macOS. На Windows те же команды запускаются напрямую (см. README).
.PHONY: install ingest-sample eval test lint app pg-up pg-migrate

install:
	pip install -e ".[dev,gigachat,ui]"

ingest-sample:
	vnd ingest data/sample/catalog.csv

eval:
	vnd eval --golden data/golden/sample.jsonl --name $(or $(NAME),run) $(if $(BASELINE),--baseline $(BASELINE))

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

app:
	python app/gradio_app.py

# --- опционально: PostgreSQL в Docker, если он доступен ---
pg-up:
	docker compose up -d db

pg-migrate:
	VND_STORE=postgres vnd migrate
