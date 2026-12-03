#!/usr/bin/env bash
# 本物の通し: admin でログイン → order.pdf を POST /api/documents → Firestore の
# tenants/{t}/orderSummaries/{orderId} が awaiting_approval になるまで最大2分待つ。
#
#   infra/deploy/smoke.sh --prepare   # 初回: smoke 用の admin を用意してから実行
#   infra/deploy/smoke.sh             # 2回目以降
#
# 同じ PDF は重複として扱われるので、毎回 PDF の末尾にコメントを足して別の文書にする。
# Firestore は、ログインした admin の ID トークンで読む（セキュリティルールも通す）。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

OWNER_EMAIL="${OWNER_EMAIL:-}"
TIMEOUT="${SMOKE_TIMEOUT:-120}"
API_URL="${API_URL:-$(run_url api)}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"; stop_proxy' EXIT

if [[ "${1:-}" == "--prepare" ]]; then
  : "${OWNER_EMAIL:?set OWNER_EMAIL (the real admin of the tenant; its tenantId claim is reused)}"
  log "prepare smoke admin $SMOKE_ADMIN_EMAIL"
  start_proxy
  (
    cd "$BACKEND_DIR"
    OPERATOR_DATABASE_URL="$(local_db_url juhacchu_operator "$(secret_value "$SECRET_OPERATOR_PW")")" \
      GOOGLE_CLOUD_PROJECT="$PROJECT_ID" OWNER_EMAIL="$OWNER_EMAIL" SMOKE_EMAIL="$SMOKE_ADMIN_EMAIL" \
      SMOKE_PASSWORD="$(secret_value "$SECRET_SMOKE_PW")" \
      uv run python "${REPO_ROOT}/infra/deploy/smoke_user.py"
  )
  stop_proxy
fi

# ---- ログイン（Firebase Auth の REST。キーとパスワードはコマンドラインに出さない） ----
API_KEY="$(secret_value "$SECRET_WEB_API_KEY")"
jq -n --arg e "$SMOKE_ADMIN_EMAIL" --arg p "$(secret_value "$SECRET_SMOKE_PW")" \
  '{email: $e, password: $p, returnSecureToken: true}' >"$WORK/login.json"
curl -sS -X POST "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword" \
  --config <(printf 'header = "X-Goog-Api-Key: %s"\n' "$API_KEY") \
  -H 'Content-Type: application/json' --data @"$WORK/login.json" >"$WORK/session.json"
rm -f "$WORK/login.json"
ID_TOKEN="$(jq -r '.idToken // empty' "$WORK/session.json")"
if [[ -z "$ID_TOKEN" ]]; then
  echo "FAIL sign-in: $(jq -c '.error.message // .' "$WORK/session.json")" >&2
  exit 1
fi
# クレームの tenantId（JWT の中身は base64url）
payload="$(cut -d. -f2 <<<"$ID_TOKEN" | tr '_-' '/+')"
while (( ${#payload} % 4 )); do payload+="="; done
TENANT_ID="$(base64 -d <<<"$payload" | jq -r '.tenantId')"
echo "signed in as $SMOKE_ADMIN_EMAIL (tenant $TENANT_ID)"

# ---- api が /api の下で生きているか ---------------------------------------------
HEALTH=$(curl -sS -o /dev/null -w '%{http_code}' "${API_URL}/api/health")
if [[ "$HEALTH" != "200" ]]; then
  echo "FAIL ${API_URL}/api/health: HTTP $HEALTH" >&2
  exit 1
fi

# ---- アップロード -------------------------------------------------------------
cp "${BACKEND_DIR}/tests/fixtures/order.pdf" "$WORK/order.pdf"
printf '\n%% juhacchu smoke %s\n' "$(date -u +%Y%m%dT%H%M%SZ)-$RANDOM" >>"$WORK/order.pdf"
START=$(date +%s)
HTTP=$(curl -sS -o "$WORK/upload.json" -w '%{http_code}' -X POST "${API_URL}/api/documents" \
  -H "Authorization: Bearer ${ID_TOKEN}" -F "file=@${WORK}/order.pdf;type=application/pdf")
if [[ "$HTTP" != "201" ]]; then
  echo "FAIL upload: HTTP $HTTP $(cat "$WORK/upload.json")" >&2
  exit 1
fi
ORDER_ID="$(jq -r '.order_id' "$WORK/upload.json")"
echo "uploaded: $(jq -c . "$WORK/upload.json")"

# ---- Firestore を待つ -------------------------------------------------------------
DOC_URL="https://firestore.googleapis.com/v1/projects/${PROJECT_ID}/databases/(default)/documents/tenants/${TENANT_ID}/orderSummaries/${ORDER_ID}"
last=""
while :; do
  elapsed=$(($(date +%s) - START))
  status="$(curl -sS "$DOC_URL" -H "Authorization: Bearer ${ID_TOKEN}" |
    jq -r '.fields.status.stringValue // ("(" + (.error.status // "no document") + ")")')"
  if [[ "$status" != "$last" ]]; then
    echo "  ${elapsed}s status=${status}"
    last="$status"
  fi
  if [[ "$status" == "awaiting_approval" ]]; then
    echo "OK awaiting_approval in ${elapsed}s (order ${ORDER_ID})"
    break
  fi
  if ((elapsed >= TIMEOUT)); then
    echo "FAIL timeout after ${elapsed}s: status=${status} (order ${ORDER_ID})" >&2
    exit 1
  fi
  sleep 2
done

# ---- パスワード設定のリンクの形（apiKey が空でなく、いまある API キーを指すこと） --------------
# Admin SDK でリンクを作るだけで送らない。リンク・oobCode・キーは表示しない。
log "password-setup link check"
VALID_API_KEYS="$(for k in $(gcloud services api-keys list --format='value(name)'); do
  gcloud services api-keys get-key-string "$k" --format='value(keyString)'
done)"
(
  cd "$BACKEND_DIR"
  GOOGLE_CLOUD_PROJECT="$PROJECT_ID" LINK_EMAIL="$SMOKE_ADMIN_EMAIL" VALID_API_KEYS="$VALID_API_KEYS" \
    uv run python "${REPO_ROOT}/infra/deploy/check_action_link.py"
)
