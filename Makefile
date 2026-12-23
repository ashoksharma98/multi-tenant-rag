# Without make (e.g. on Windows), run the commands directly.
.PHONY: up test-services test eval eval-embed

up:
	docker compose up --build

test-services:
	docker compose -f docker-compose.test.yml up -d --wait

test: test-services
	uv run pytest -n 2

# Retrieval metrics on the labelled corpus. Needs no API key.
eval: test-services
	uv run python -m evals.run_eval

# Re-embed after changing the corpus, questions, chunker or model. Uses Azure from .env.
eval-embed:
	uv run python -m evals.embed
