# shellcheck shell=bash
# setup.sh / deploy.sh / smoke.sh が共通で読む設定。値はすべて環境変数で上書きできる。
# 秘密（DB のパスワード・API キー）はここに書かない。Secret Manager に置く。

PROJECT_ID="${PROJECT_ID:-order-management-agent-26}"
REGION="${REGION:-asia-northeast1}"

# gcloud の既定のプロジェクト（~/.config/gcloud）を書き換えずに、このプロジェクトだけを操作する
export CLOUDSDK_CORE_PROJECT="$PROJECT_ID"
export CLOUDSDK_RUN_REGION="$REGION"
# 手元の ADC（Python の google-auth・firebase-admin）の割り当ても、このプロジェクトに付ける
export GOOGLE_CLOUD_QUOTA_PROJECT="$PROJECT_ID"

SQL_INSTANCE="${SQL_INSTANCE:-juhacchu-db}"
SQL_TIER="${SQL_TIER:-db-f1-micro}"
DB_NAME="${DB_NAME:-juhacchu}"
INSTANCE_CONNECTION_NAME="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
PROXY_PORT="${PROXY_PORT:-15432}"

BUCKET="${BUCKET:-${PROJECT_ID}-documents}"
QUEUE="${QUEUE:-pipeline}"
MAX_TASK_ATTEMPTS=5 # = Settings.max_task_attempts
AR_REPO="${AR_REPO:-juhacchu}"
IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/backend"
SCHEDULER_JOB="${SCHEDULER_JOB:-sweep}"

sa_email() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
API_SA="$(sa_email api-sa)"
WORKER_SA="$(sa_email worker-sa)"
TASKS_INVOKER_SA="$(sa_email tasks-invoker-sa)"
SCHEDULER_SA="$(sa_email scheduler-sa)"

# Secret Manager のシークレット名（値は setup.sh が作る）
SECRET_POSTGRES_PW=db-postgres-password
SECRET_MIGRATOR_PW=db-migrator-password
SECRET_APP_PW=db-app-password
SECRET_OPERATOR_PW=db-operator-password
SECRET_APP_DB_URL=app-database-url
SECRET_WEB_API_KEY=firebase-web-api-key
SECRET_SMOKE_PW=smoke-admin-password
# Firebase の Web アプリ。その API キー（Browser key）を FIREBASE_WEB_API_KEY に使い、使える API を絞る
WEB_APP_NAME=juhacchu-web
BROWSER_KEY_APIS=(identitytoolkit.googleapis.com securetoken.googleapis.com
  firestore.googleapis.com firebaseinstallations.googleapis.com)

SMOKE_ADMIN_EMAIL="${SMOKE_ADMIN_EMAIL:-smoke-admin@example.com}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/services/backend"

log() { printf '\n==> %s\n' "$*" >&2; }
skip() { printf '    (skip) %s\n' "$*" >&2; }

secret_value() { gcloud secrets versions access latest --secret="$1"; }

project_number() { gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)'; }

# Cloud Run のサービスの決まった URL（https://<service>-<project number>.<region>.run.app）
run_url() { echo "https://$1-$(project_number).${REGION}.run.app"; }

access_token() { gcloud auth print-access-token; }

# Google の REST API を、このプロジェクトの課金・割り当てで呼ぶ（ユーザーの ADC 向け）
gapi() {
  local method="$1" url="$2"
  shift 2
  curl -sS -X "$method" "$url" \
    -H "Authorization: Bearer $(access_token)" \
    -H "X-Goog-User-Project: ${PROJECT_ID}" \
    -H "Content-Type: application/json" "$@"
}

cloud_sql_proxy_bin() {
  if command -v cloud-sql-proxy >/dev/null 2>&1; then
    command -v cloud-sql-proxy
  else
    # gcloud components install cloud-sql-proxy で入る場所
    echo "$(gcloud info --format='value(installation.sdk_root)')/bin/cloud-sql-proxy"
  fi
}

# Cloud SQL Auth Proxy を 127.0.0.1:$PROXY_PORT で起動する。終了時に止める（trap は呼び出し側）。
start_proxy() {
  local bin
  bin="$(cloud_sql_proxy_bin)"
  "$bin" --port "$PROXY_PORT" --address 127.0.0.1 --quota-project "$PROJECT_ID" \
    "$INSTANCE_CONNECTION_NAME" >/dev/null 2>&1 &
  PROXY_PID=$!
  for _ in $(seq 1 30); do
    if nc -z 127.0.0.1 "$PROXY_PORT" 2>/dev/null; then return 0; fi
    sleep 1
  done
  echo "cloud-sql-proxy did not start" >&2
  return 1
}

stop_proxy() { if [[ -n "${PROXY_PID:-}" ]]; then kill "$PROXY_PID" 2>/dev/null || true; fi; }

local_db_url() { # $1=role $2=password
  echo "postgresql+psycopg://$1:$2@127.0.0.1:${PROXY_PORT}/${DB_NAME}"
}
