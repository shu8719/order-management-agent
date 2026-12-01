#!/usr/bin/env bash
# 1回だけ実行する土台づくり（何度実行してもよい。あるものは飛ばす）。
#
#   BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX infra/deploy/setup.sh
#
# 前提: gcloud と firebase にログイン済み、プロジェクトは作成済み
#   （gcloud projects create $PROJECT_ID。組織・フォルダなし）。
# 秘密は Secret Manager にだけ置き、画面に出さない。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

# ---- 請求先 ---------------------------------------------------------------
log "billing"
if [[ "$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingEnabled)')" == "True" ]]; then
  skip "billing already enabled"
else
  : "${BILLING_ACCOUNT:?set BILLING_ACCOUNT to link billing}"
  gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
fi

# ---- API ------------------------------------------------------------------
log "enable APIs"
gcloud services enable \
  run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  sqladmin.googleapis.com secretmanager.googleapis.com cloudtasks.googleapis.com \
  cloudscheduler.googleapis.com firestore.googleapis.com storage.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com identitytoolkit.googleapis.com \
  apikeys.googleapis.com firebase.googleapis.com firebasehosting.googleapis.com \
  firebaserules.googleapis.com cloudresourcemanager.googleapis.com serviceusage.googleapis.com

# ---- 秘密 -----------------------------------------------------------------
secret_exists() { gcloud secrets describe "$1" >/dev/null 2>&1; }
secret_has_version() { [[ -n "$(gcloud secrets versions list "$1" --filter='state=ENABLED' --limit=1 --format='value(name)' 2>/dev/null)" ]]; }

# 標準入力の値でシークレットを作る（値のある版がすでにあれば何もしない）
put_secret_once() {
  local name="$1"
  if secret_exists "$name" && secret_has_version "$name"; then
    skip "secret $name"
    cat >/dev/null
    return
  fi
  secret_exists "$name" || gcloud secrets create "$name" --replication-policy=automatic >/dev/null
  gcloud secrets versions add "$name" --data-file=- >/dev/null
  echo "    created secret $name" >&2
}

random_password() { openssl rand -hex 20 | tr -d '\n'; } # 160 bit。URL にそのまま入る文字だけ

log "secrets (DB passwords)"
for s in "$SECRET_POSTGRES_PW" "$SECRET_MIGRATOR_PW" "$SECRET_APP_PW" "$SECRET_OPERATOR_PW" "$SECRET_SMOKE_PW"; do
  if secret_exists "$s" && secret_has_version "$s"; then skip "secret $s"; else random_password | put_secret_once "$s"; fi
done

# ---- サービスアカウント（鍵は作らない。Cloud Run に付ける） ------------------
log "service accounts"
for sa in api-sa worker-sa tasks-invoker-sa scheduler-sa; do
  if gcloud iam service-accounts describe "$(sa_email "$sa")" >/dev/null 2>&1; then
    skip "$sa"
  else
    gcloud iam service-accounts create "$sa" --display-name="juhacchu $sa"
  fi
done
# 作成直後は IAM に反映されるまで少しかかる
sleep 5

project_role() { # $1=member $2=role
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="$1" --role="$2" \
    --condition=None >/dev/null
}

log "IAM (least privilege)"
for sa in "$API_SA" "$WORKER_SA"; do
  project_role "serviceAccount:$sa" roles/cloudsql.client
  project_role "serviceAccount:$sa" roles/datastore.user
done
# 利用者の作成・クレームの設定（招待）は api だけ
project_role "serviceAccount:$API_SA" roles/firebaseauth.admin
# api・worker は、tasks-invoker-sa の OIDC トークンを付けたタスクを作れる（actAs）
for sa in "$API_SA" "$WORKER_SA"; do
  gcloud iam service-accounts add-iam-policy-binding "$TASKS_INVOKER_SA" \
    --member="serviceAccount:$sa" --role=roles/iam.serviceAccountUser >/dev/null
done

# ---- Artifact Registry -----------------------------------------------------
log "artifact registry"
if gcloud artifacts repositories describe "$AR_REPO" --location="$REGION" >/dev/null 2>&1; then
  skip "repo $AR_REPO"
else
  gcloud artifacts repositories create "$AR_REPO" --repository-format=docker --location="$REGION"
fi
# Cloud Build（既定の Compute のサービスアカウント）が push・ログ出力できるようにする
COMPUTE_SA="$(project_number)-compute@developer.gserviceaccount.com"
project_role "serviceAccount:$COMPUTE_SA" roles/artifactregistry.writer
project_role "serviceAccount:$COMPUTE_SA" roles/logging.logWriter
project_role "serviceAccount:$COMPUTE_SA" roles/storage.objectViewer

# ---- Cloud Storage ---------------------------------------------------------
log "bucket"
if gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  skip "gs://$BUCKET"
else
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi
for sa in "$API_SA" "$WORKER_SA"; do
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
    --member="serviceAccount:$sa" --role=roles/storage.objectAdmin >/dev/null
done

# ---- Cloud Tasks -----------------------------------------------------------
log "cloud tasks queue $QUEUE"
# 同時配信は worker の受け口（max-instances 2 × concurrency 5 = 10）に合わせる。超えると 429 が
# 失敗した試行に数えられ、受け取られないまま再試行を使い切りやすくなる。
QUEUE_FLAGS=(--location="$REGION" --max-attempts="$MAX_TASK_ATTEMPTS"
  --min-backoff=10s --max-backoff=300s --max-doublings=4 --max-concurrent-dispatches=10)
if gcloud tasks queues describe "$QUEUE" --location="$REGION" >/dev/null 2>&1; then
  gcloud tasks queues update "$QUEUE" "${QUEUE_FLAGS[@]}" >/dev/null
  skip "queue $QUEUE exists (retry settings re-applied)"
else
  gcloud tasks queues create "$QUEUE" "${QUEUE_FLAGS[@]}"
fi
for sa in "$API_SA" "$WORKER_SA"; do
  gcloud tasks queues add-iam-policy-binding "$QUEUE" --location="$REGION" \
    --member="serviceAccount:$sa" --role=roles/cloudtasks.enqueuer >/dev/null
done

# ---- Firestore -------------------------------------------------------------
log "firestore (native, $REGION)"
if gcloud firestore databases describe --database='(default)' >/dev/null 2>&1; then
  skip "firestore (default)"
else
  gcloud firestore databases create --location="$REGION" --type=firestore-native
fi

# ---- Cloud SQL -------------------------------------------------------------
log "cloud sql $SQL_INSTANCE (PostgreSQL 17, $SQL_TIER)"
if gcloud sql instances describe "$SQL_INSTANCE" >/dev/null 2>&1; then
  skip "instance $SQL_INSTANCE"
else
  # 公開IPはあるが承認済みネットワークは空。接続は Cloud SQL コネクタ（Auth Proxy・Cloud Run）だけ。
  gcloud sql instances create "$SQL_INSTANCE" \
    --database-version=POSTGRES_17 --edition=ENTERPRISE --tier="$SQL_TIER" \
    --region="$REGION" --storage-type=SSD --storage-size=10GB \
    --ssl-mode=TRUSTED_CLIENT_CERTIFICATE_REQUIRED \
    --root-password="$(secret_value "$SECRET_POSTGRES_PW")"
fi
until [[ "$(gcloud sql instances describe "$SQL_INSTANCE" --format='value(state)')" == "RUNNABLE" ]]; do
  echo "    waiting for $SQL_INSTANCE to become RUNNABLE..." >&2
  sleep 20
done
if gcloud sql databases describe "$DB_NAME" --instance="$SQL_INSTANCE" >/dev/null 2>&1; then
  skip "database $DB_NAME"
else
  gcloud sql databases create "$DB_NAME" --instance="$SQL_INSTANCE"
fi

# DB ユーザーは SQL で作る（gcloud sql users create で作ると cloudsqlsuperuser の
# メンバーになってしまうため）。postgres で Auth Proxy 越しに bootstrap_db.py を実行する。
log "database roles, extension, grants"
trap stop_proxy EXIT
start_proxy
(
  cd "$BACKEND_DIR"
  ADMIN_DATABASE_URL="$(local_db_url postgres "$(secret_value "$SECRET_POSTGRES_PW")")" \
    MIGRATOR_PASSWORD="$(secret_value "$SECRET_MIGRATOR_PW")" \
    APP_PASSWORD="$(secret_value "$SECRET_APP_PW")" \
    OPERATOR_PASSWORD="$(secret_value "$SECRET_OPERATOR_PW")" \
    uv run python "${REPO_ROOT}/infra/deploy/bootstrap_db.py"
)
stop_proxy

# Cloud Run の api・worker が使う接続文字列（Unix ソケット）
APP_URL="postgresql+psycopg://juhacchu_app:$(secret_value "$SECRET_APP_PW")@/${DB_NAME}?host=/cloudsql/${INSTANCE_CONNECTION_NAME}"
printf '%s' "$APP_URL" | put_secret_once "$SECRET_APP_DB_URL"
unset APP_URL

# ---- Firebase / Identity Platform ------------------------------------------
log "firebase"
if [[ "$(gapi GET "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}" | jq -r '.projectId // empty')" == "$PROJECT_ID" ]]; then
  skip "firebase already added"
else
  firebase projects:addfirebase "$PROJECT_ID"
fi

log "identity platform"
CONFIG_URL="https://identitytoolkit.googleapis.com/admin/v2/projects/${PROJECT_ID}/config"
if [[ "$(gapi GET "$CONFIG_URL" | jq -r '.subtype // empty')" == "IDENTITY_PLATFORM" ]]; then
  skip "identity platform already initialized"
else
  gapi POST "https://identitytoolkit.googleapis.com/v2/projects/${PROJECT_ID}/identityPlatform:initializeAuth" \
    -d '{}' | jq -c 'if .error then . else "initialized" end'
fi
# メール/パスワードでのログインを有効にし、自分での登録（signUp）を無効にする
gapi PATCH "${CONFIG_URL}?updateMask=signIn.email.enabled,signIn.email.passwordRequired,client.permissions.disabledUserSignup" \
  -d '{"signIn":{"email":{"enabled":true,"passwordRequired":true}},"client":{"permissions":{"disabledUserSignup":true}}}' |
  jq -c '{email: .signIn.email, permissions: .client.permissions, error: .error}'

# サーバー（api・CLI）が sendOobCode・smoke が signInWithPassword に使う API キー。
# HTTP リファラーの制限は付けない（サーバーからの呼び出しが 403 になるため）。
# 代わりに使える API を Identity Toolkit だけに絞る。
log "server API key (identitytoolkit only)"
KEY_NAME="$(gcloud services api-keys list --filter="displayName=${API_KEY_DISPLAY_NAME}" --format='value(name)' | head -1)"
if [[ -z "$KEY_NAME" ]]; then
  gcloud services api-keys create --display-name="$API_KEY_DISPLAY_NAME" \
    --api-target=service=identitytoolkit.googleapis.com >/dev/null 2>&1 # 結果にキーが入るので出さない
  KEY_NAME="$(gcloud services api-keys list --filter="displayName=${API_KEY_DISPLAY_NAME}" --format='value(name)' | head -1)"
else
  skip "api key $API_KEY_DISPLAY_NAME"
fi
gcloud services api-keys get-key-string "$KEY_NAME" --format='value(keyString)' | tr -d '\n' |
  put_secret_once "$SECRET_WEB_API_KEY"

# Cloud Run のサービスアカウントは、自分の使うシークレットだけ読める
log "secret access"
for s in "$SECRET_APP_DB_URL" "$SECRET_WEB_API_KEY"; do
  gcloud secrets add-iam-policy-binding "$s" --member="serviceAccount:$API_SA" \
    --role=roles/secretmanager.secretAccessor >/dev/null
done
gcloud secrets add-iam-policy-binding "$SECRET_APP_DB_URL" --member="serviceAccount:$WORKER_SA" \
  --role=roles/secretmanager.secretAccessor >/dev/null

log "setup done ($PROJECT_ID)"
