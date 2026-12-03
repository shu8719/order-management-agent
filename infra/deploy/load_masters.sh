#!/usr/bin/env bash
# 取引先・品番・在庫・入荷予定を CSV から入れる（手元から juhacchu_operator で。(会社, code) で上書き）。
# 段3で画面からの登録が入るまでの入口。誤りが1行でもあれば何も書かない。
#
#   infra/deploy/load_masters.sh --tenant-id <会社ID> \
#       --customers data/samples/customers.csv --products data/samples/products.csv \
#       --inventory data/samples/inventory.csv --inbound data/samples/inbound.csv
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

trap stop_proxy EXIT
start_proxy
# CSV のパスは呼んだ場所から読む（cd しない）
OPERATOR_DATABASE_URL="$(local_db_url juhacchu_operator "$(secret_value "$SECRET_OPERATOR_PW")")" \
  uv run --project "$BACKEND_DIR" python -m juhacchu.tenants.cli load-masters "$@"
