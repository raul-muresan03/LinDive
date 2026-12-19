.PHONY: ci fmt test

ci:
	uv run ruff check src tests
	uv run ruff format --check src tests
	uv run pytest -q

fmt:
	uv run ruff format src tests
	uv run ruff check src tests

test:
	uv run pytest -q
