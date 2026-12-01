#!/usr/bin/env bash
# 会社と最初の admin を作る（手元から juhacchu_operator で。パスワード設定のメールが届く）。
#
#   infra/deploy/create_tenant.sh --name 大阪精機 --admin-email someone@example.com
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

trap stop_proxy EXIT
start_proxy
cd "$BACKEND_DIR"
OPERATOR_DATABASE_URL="$(local_db_url juhacchu_operator "$(secret_value "$SECRET_OPERATOR_PW")")" \
  FIREBASE_WEB_API_KEY="$(secret_value "$SECRET_WEB_API_KEY")" \
  JUHACCHU_PROJECT_ID="$PROJECT_ID" GOOGLE_CLOUD_PROJECT="$PROJECT_ID" \
  uv run python -m juhacchu.tenants.cli create "$@"
