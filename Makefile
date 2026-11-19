.PHONY: install up down migrate ingest-sample eval test lint app

install:
	pip install -e ".[dev,postgres,gigachat,openai,ui]"

up:
	docker compose up -d db
	docker compose run --rm migrate

down:
	docker compose down

migrate:
	vnd migrate

ingest-sample:
	vnd ingest data/sample/catalog.csv

eval:
	vnd eval --golden data/golden/sample.jsonl --name $(or $(NAME),run) $(if $(BASELINE),--baseline $(BASELINE))

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

app:
	streamlit run app/streamlit_app.py
