.PHONY: check lint type test contract

check: lint type test

lint:
	uv run ruff check . && uv run ruff format --check .

type:
	uv run pyright

test:
	uv run pytest -q

contract:
	uv run python scripts/export_contract.py
