#!/usr/bin/env bash
# 本物の通し（Hosting の /api 経由、本物の Gemini と埋め込み）:
#   admin でログイン → ダミー注文書を1枚つくる（data/dummy/generate.py。seed は毎回新しく、
#   発行日の起点は今日。二重取り込みにならない）→ POST /api/documents →
#   Firestore の tenants/{t}/orderSummaries/{orderId} が awaiting_approval か needs_review になるまで待つ →
#   needs_review（照合・在庫などで止まった）なら今の版で承認して再開（最大 SMOKE_MAX_RESUMES 回。
#   在庫で止まり回答納期の無い明細には、先の日付の回答納期を入れる）→ 最後の承認（確定）→
#   POST /api/exports → CSV にこの注文の行が、注文の明細の数だけあることを確かめる →
#   段階の記録（stage_runs のモデル・トークン数）・照合の決め方・仮引当・回答の下書きの件名を出す。
#   在庫の数は成否に関わらない（仮引当の数は出すだけ）。
#
#   infra/deploy/smoke.sh --prepare   # 初回: smoke 用の admin を用意してから実行
#   infra/deploy/smoke.sh             # 2回目以降
#
# 前提: smoke 用の admin の会社に、見本のマスタ・在庫・入荷予定（data/samples/ の4つの CSV）を
# load_masters.sh で入れてあること（受付が取引先を、照合係が品番を特定できるように）。
# ダミー注文書の代わりに決まった PDF を上げるときは SAMPLE_PDF=<path>（末尾にコメントを足して別の文書にする）。
# Firestore は、ログインした admin の ID トークンで読む（セキュリティルールも通す）。
# ID トークン・API キー・パスワードはコマンドラインに出さない（curl の --config で渡す）。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

OWNER_EMAIL="${OWNER_EMAIL:-}"
TIMEOUT="${SMOKE_TIMEOUT:-300}"
# 既定は Hosting（/api/** を Cloud Run の api へ中継）。Cloud Run を直接試すなら API_URL=$(run_url api)
API_URL="${API_URL:-https://${PROJECT_ID}.web.app}"
SAMPLE_PDF="${SAMPLE_PDF:-}"
SMOKE_SEED="${SMOKE_SEED:-$(date +%s)}"
SMOKE_FONT="${SMOKE_FONT:-/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc}"
SMOKE_MAX_RESUMES="${SMOKE_MAX_RESUMES:-4}"
TODAY_JST="$(TZ=Asia/Tokyo date +%Y-%m-%d)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"; stop_proxy' EXIT

operator_env() { # juhacchu_operator の接続文字列（Auth Proxy 越し）を環境変数で渡して実行する
  OPERATOR_DATABASE_URL="$(local_db_url juhacchu_operator "$(secret_value "$SECRET_OPERATOR_PW")")" "$@"
}

if [[ "${1:-}" == "--prepare" ]]; then
  : "${OWNER_EMAIL:?set OWNER_EMAIL (the real admin of the tenant; its tenantId claim is reused)}"
  log "prepare smoke admin $SMOKE_ADMIN_EMAIL"
  start_proxy
  (
    cd "$BACKEND_DIR"
    GOOGLE_CLOUD_PROJECT="$PROJECT_ID" OWNER_EMAIL="$OWNER_EMAIL" SMOKE_EMAIL="$SMOKE_ADMIN_EMAIL" \
      SMOKE_PASSWORD="$(secret_value "$SECRET_SMOKE_PW")" \
      operator_env uv run python "${REPO_ROOT}/infra/deploy/smoke_user.py"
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

# 以降の API・Firestore の呼び出しに付ける認証ヘッダ（ファイルに置き、コマンドラインに出さない）
umask 077
printf 'header = "Authorization: Bearer %s"\n' "$ID_TOKEN" >"$WORK/auth.cfg"
api() { # $1=method $2=path（/api の下） 残り=curl の引数。本文を標準出力、HTTP の番号を $WORK/code に
  local method="$1" path="$2"
  shift 2
  curl -sS -X "$method" "${API_URL}/api${path}" --config "$WORK/auth.cfg" \
    -o "$WORK/body" -w '%{http_code}' "$@" >"$WORK/code"
  cat "$WORK/body"
}
expect() { # $1=期待する HTTP の番号 $2=何の呼び出しか
  if [[ "$(cat "$WORK/code")" != "$1" ]]; then
    echo "FAIL $2: HTTP $(cat "$WORK/code") $(head -c 500 "$WORK/body")" >&2
    exit 1
  fi
}

# ---- api が /api の下で生きているか（Hosting の中継を通る） -------------------------
HEALTH=$(curl -sS -o /dev/null -w '%{http_code}' "${API_URL}/api/health")
if [[ "$HEALTH" != "200" ]]; then
  echo "FAIL ${API_URL}/api/health: HTTP $HEALTH" >&2
  exit 1
fi
echo "api via ${API_URL}/api: healthy"

# ---- アップロード（ダミー注文書。決まった PDF なら末尾にコメントを足す） -----------------
if [[ -n "$SAMPLE_PDF" ]]; then
  cp "$SAMPLE_PDF" "$WORK/order.pdf"
  printf '\n%% juhacchu smoke %s\n' "$(date -u +%Y%m%dT%H%M%SZ)-$RANDOM" >>"$WORK/order.pdf"
  echo "sample: $SAMPLE_PDF"
else
  uv run --project "$BACKEND_DIR" python "${REPO_ROOT}/data/dummy/generate.py" \
    --font "$SMOKE_FONT" --count 1 --seed "$SMOKE_SEED" --issue-from "$TODAY_JST" \
    --out "$WORK/dummy" >/dev/null
  cp "$WORK/dummy/order-0001.pdf" "$WORK/order.pdf"
  echo "dummy (seed ${SMOKE_SEED}, issue-from ${TODAY_JST}): $(jq -c '{customer_code, order_number,
    issue_date, requested_date, lines: (.lines | length),
    code_printed: ([.lines[] | select(.code_printed)] | length), variations}' "$WORK/dummy/order-0001.json")"
fi
START=$(date +%s)
api POST /documents -F "file=@${WORK}/order.pdf;type=application/pdf" >"$WORK/upload.json"
expect 201 upload
ORDER_ID="$(jq -r '.order_id' "$WORK/upload.json")"
RECEIPT_NO="$(jq -r '.receipt_no' "$WORK/upload.json")"
echo "uploaded: $(jq -c . "$WORK/upload.json")"
if [[ "$(jq -r .duplicate "$WORK/upload.json")" == "true" ]]; then
  echo "FAIL upload was treated as a duplicate (use a new SMOKE_SEED)" >&2
  exit 1
fi

# ---- Firestore の要約の status を待つ --------------------------------------------------
DOC_URL="https://firestore.googleapis.com/v1/projects/${PROJECT_ID}/databases/(default)/documents/tenants/${TENANT_ID}/orderSummaries/${ORDER_ID}"
MIN_VERSION=0 # 承認の後は、その版より新しい要約だけを見る（承認前の needs_review を読み違えない）
PATH_LOG=()   # 通った status（と秒数）
wait_status() { # 引数のどれかの status になるまで待つ。なった status を STATUS に入れる
  local last="" elapsed doc version
  while :; do
    elapsed=$(($(date +%s) - START))
    doc="$(curl -sS "$DOC_URL" --config "$WORK/auth.cfg")"
    STATUS="$(jq -r '.fields.status.stringValue // ("(" + (.error.status // "no document") + ")")' <<<"$doc")"
    version="$(jq -r '.fields.version.integerValue // "0"' <<<"$doc")"
    if ((version < MIN_VERSION)); then STATUS="(stale v${version})"; fi
    if [[ "$STATUS" != "$last" ]]; then
      echo "  ${elapsed}s status=${STATUS}"
      [[ "$STATUS" == \(* ]] || PATH_LOG+=("${STATUS}@${elapsed}s")
      last="$STATUS"
    fi
    for want in "$@"; do [[ "$STATUS" == "$want" ]] && return 0; done
    if [[ "$STATUS" == "failed" ]] || ((elapsed >= TIMEOUT)); then
      echo "FAIL after ${elapsed}s: status=${STATUS} (order ${ORDER_ID})" >&2
      api GET "/orders/${ORDER_ID}" | jq -c '{status, stage, failure_reason, review_reasons}' >&2 || true
      exit 1
    fi
    sleep 2
  done
}
order_version() { api GET "/orders/${ORDER_ID}" >"$WORK/order.json"; expect 200 "GET /orders/${ORDER_ID}"; jq -r .version "$WORK/order.json"; }
approve() { # $1=期待する outcome。在庫で止まった注文は、回答納期の無い明細（在庫が足りない等）に先の日付を入れる
  local version reply_date
  version="$(order_version)"
  reply_date="$(python3 -c 'import datetime as d; print(d.date.today() + d.timedelta(days=30))')"
  jq --argjson v "$version" --arg d "$reply_date" '{version: $v, line_edits: (
      if .status == "needs_review" and .stage == "allocation" then
        [.lines[] | select(.reply_date == null and .allocation_outcome != null
          and .allocation_outcome != "allocated") | {line_no, reply_date: $d}]
      else [] end)}' "$WORK/order.json" >"$WORK/approve.json"
  api POST "/orders/${ORDER_ID}/approve" -H 'Content-Type: application/json' \
    --data @"$WORK/approve.json" >"$WORK/approved.json"
  expect 200 "approve (${1})"
  local outcome
  outcome="$(jq -r .outcome "$WORK/approved.json")"
  if [[ "$outcome" != "$1" ]]; then
    echo "FAIL approve: outcome=${outcome}, expected $1" >&2
    exit 1
  fi
  MIN_VERSION="$(jq -r .order.version "$WORK/approved.json")"
  echo "  approved: outcome=${outcome} version=${MIN_VERSION} reply_date_edits=$(jq '.line_edits | length' "$WORK/approve.json")"
}

wait_status awaiting_approval needs_review
FIRST_STATUS="$STATUS"
echo "OK ${FIRST_STATUS} in $(($(date +%s) - START))s (order ${ORDER_ID})"
order_version >/dev/null
jq -c '{customer: .customer.name, order_number, requested_date, stage, review_reasons,
  lines: [.lines[] | {line_no, raw_code, raw_name, quantity, unit, product_code}]}' "$WORK/order.json"

# 原本のページ画像の署名付き URL（api-sa の signBlob）が開けること
PAGE_URL="$(jq -r '.pages[0].url // empty' "$WORK/order.json")"
if [[ -z "$PAGE_URL" ]]; then
  echo "FAIL order detail has no page image URL (signBlob?)" >&2
  exit 1
fi
PAGE_HTTP=$(curl -sS -o /dev/null -w '%{http_code}' "$PAGE_URL")
unset PAGE_URL
[[ "$PAGE_HTTP" == "200" ]] || { echo "FAIL page image URL: HTTP $PAGE_HTTP" >&2; exit 1; }
echo "page image URL: HTTP 200"

RESUMES=0
while [[ "$STATUS" == "needs_review" ]]; do
  if ((RESUMES >= SMOKE_MAX_RESUMES)); then
    echo "FAIL still needs_review after ${RESUMES} resumes (order ${ORDER_ID})" >&2
    exit 1
  fi
  order_version >/dev/null
  echo "  needs_review at $(jq -r .stage "$WORK/order.json"): $(jq -c .review_reasons "$WORK/order.json")"
  approve resumed
  RESUMES=$((RESUMES + 1))
  wait_status awaiting_approval needs_review
done
order_version >/dev/null
LINE_COUNT="$(jq '.lines | length' "$WORK/order.json")"
echo "awaiting_approval: $(jq -c '{lines: [.lines[] | {line_no, product_code, quantity, unit,
  allocation_outcome, allocated_quantity, reply_date}], reply_draft: (.reply_draft != null)}' "$WORK/order.json")"
approve confirmed

# ---- CSV 出力 ---------------------------------------------------------------------
api POST /exports >"$WORK/export.json"
expect 200 "POST /exports"
EXPORT_ID="$(jq -r .id "$WORK/export.json")"
echo "export: $(jq -c '{id, order_count, encoding}' "$WORK/export.json")"
api GET "/exports/${EXPORT_ID}.csv" >"$WORK/export.csv"
expect 200 "GET /exports/${EXPORT_ID}.csv"
ENCODING="$(jq -r .encoding "$WORK/export.json")"
CSV_LINES="$(python3 - "$WORK/export.csv" "$ENCODING" "$RECEIPT_NO" <<'PY'
import csv, io, sys
path, encoding, receipt_no = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path, "rb").read().decode("utf-8-sig" if encoding == "utf-8-sig" else "cp932")
rows = list(csv.DictReader(io.StringIO(text)))
print(sum(1 for r in rows if r.get("受注番号") == receipt_no))
PY
)"
if [[ "$CSV_LINES" != "$LINE_COUNT" ]]; then
  echo "FAIL CSV has ${CSV_LINES} rows for receipt ${RECEIPT_NO}, expected ${LINE_COUNT} (order lines)" >&2
  exit 1
fi
echo "status path: ${PATH_LOG[*]} -> confirmed (resumes ${RESUMES})"
echo "OK ${FIRST_STATUS} -> confirmed -> exported: CSV has ${CSV_LINES} rows for receipt ${RECEIPT_NO} ($(($(date +%s) - START))s)"

# ---- 段階の記録（モデル・トークン数）・照合の決め方・仮引当・回答の下書きの件名 ----------------
log "stage_runs (order ${ORDER_ID})"
start_proxy
(
  cd "$BACKEND_DIR"
  TENANT_ID="$TENANT_ID" ORDER_ID="$ORDER_ID" \
    operator_env uv run python "${REPO_ROOT}/infra/deploy/smoke_stage_runs.py"
)
stop_proxy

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
