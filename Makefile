.PHONY: up down test integration-test lint format ingest eval-smoke eval-rag-off eval-rag-on

up:
	docker compose up --build -d

down:
	docker compose down

test:
	python -m pytest -m "not integration"

integration-test:
	docker compose exec -e RUN_DISTRIBUTED_INTEGRATION_TESTS=true api-1 pytest tests/test_distributed_integration.py

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

ingest:
	docker compose run --rm api-1 python -m app.rag.ingest

eval-smoke:
	docker compose exec -e EVAL_RAG_ENABLED=true api-1 python -m evaluation.run --smoke

eval-rag-off:
	docker compose exec -e EVAL_RAG_ENABLED=false api-1 python -m evaluation.run

eval-rag-on:
	docker compose exec -e EVAL_RAG_ENABLED=true api-1 python -m evaluation.run
