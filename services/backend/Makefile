.PHONY: check lint type test contract

# パッケージの外の評価・ダミー生成のスクリプトも同じ設定で検査する（pyright は pyproject の include）
DATA = ../../data/eval ../../data/dummy

check: lint type test

lint:
	uv run ruff check . $(DATA) && uv run ruff format --check . $(DATA)

type:
	uv run pyright

test:
	uv run pytest -q

contract:
	uv run python scripts/export_contract.py
