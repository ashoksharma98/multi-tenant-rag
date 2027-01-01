# Without make (e.g. on Windows), run the commands directly.
.PHONY: up migrate lint hooks test-services test eval eval-answers eval-embed

up:
	docker compose up --build

# Applies migrations to the database in .env.
migrate:
	uv run alembic upgrade head

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

hooks:
	uv run pre-commit install

test-services:
	docker compose -f docker-compose.test.yml up -d --wait

test: test-services
	uv run pytest -n 2

# Retrieval metrics on the labelled corpus. Needs no API key.
eval: test-services
	uv run python -m evals.run_eval

# Answer quality, with real LLM calls through Groq. Prints an estimate first.
eval-answers: test-services
	uv run python -m evals.answers --run

# Re-embed after changing the corpus, questions, chunker or model. Uses Azure from .env.
eval-embed:
	uv run python -m evals.embed
