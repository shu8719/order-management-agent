.PHONY: check backend-check web-check rules-check adapter-check contract-check

check:
	$(MAKE) backend-check
	$(MAKE) web-check
	$(MAKE) rules-check
	$(MAKE) adapter-check
	$(MAKE) contract-check

backend-check:
	$(MAKE) -C services/backend check

web-check:
	cd apps/web && pnpm check && pnpm test && pnpm test:e2e

# Firestore のエミュレータ（firebase-tools は infra/firestore の devDependency）。
FIRESTORE_EMULATOR = cd infra/firestore && pnpm exec firebase emulators:exec --project demo-juhacchu --only firestore

rules-check:
	$(FIRESTORE_EMULATOR) "pnpm exec vitest run"

# FirestoreSummaryStore（バックエンド）をエミュレータで確かめる
adapter-check:
	$(FIRESTORE_EMULATOR) "cd ../../services/backend && uv run pytest -q tests/test_firestore_adapter.py"

contract-check:
	$(MAKE) -C services/backend contract
	cd apps/web && pnpm contract:check

