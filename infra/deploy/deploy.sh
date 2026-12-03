#!/usr/bin/env bash
# イメージを作り、マイグレーションを当て、api・worker・見回りのジョブ・Firebase を置く。
#
#   infra/deploy/deploy.sh                 # すべて
#   infra/deploy/deploy.sh worker          # 一部だけ（build migrate worker api scheduler web）
#
# build を飛ばしたときは、Artifact Registry の最新のイメージ（または $IMAGE）を使う。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

STEPS=("$@")
[[ ${#STEPS[@]} -eq 0 ]] && STEPS=(build migrate worker api scheduler web)
want() { [[ " ${STEPS[*]} " == *" $1 "* ]]; }

WORKER_URL="$(run_url worker)"
API_URL="$(run_url api)"

# ---- build（Cloud Build。手元に Docker は要らない） ----------------------------
if want build; then
  TAG="$(git -C "$REPO_ROOT" rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M%S)"
  IMAGE="${IMAGE_BASE}:${TAG}"
  log "build $IMAGE"
  gcloud builds submit "$BACKEND_DIR" --tag "$IMAGE" --ignore-file=.dockerignore --quiet
fi
if [[ -z "${IMAGE:-}" ]]; then
  DIGEST="$(gcloud artifacts docker images list "$IMAGE_BASE" --sort-by=~UPDATE_TIME --limit=1 --format='value(version)')"
  IMAGE="${IMAGE_BASE}@${DIGEST}"
fi

# ---- migrate（juhacchu_migrator で直接ログインする。SET ROLE はしない） -----------
if want migrate; then
  log "alembic upgrade head (as juhacchu_migrator)"
  trap stop_proxy EXIT
  start_proxy
  (
    cd "$BACKEND_DIR"
    JUHACCHU_MIGRATOR_DATABASE_URL="$(local_db_url juhacchu_migrator "$(secret_value "$SECRET_MIGRATOR_PW")")" \
      bash -c 'uv run alembic upgrade head && uv run alembic current'
  )
  stop_proxy
fi

COMMON_ENV="JUHACCHU_ENVIRONMENT=prod,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},JUHACCHU_PROJECT_ID=${PROJECT_ID}"
COMMON_ENV+=",JUHACCHU_REGION=${REGION},JUHACCHU_BUCKET=${BUCKET},JUHACCHU_TASK_QUEUE=${QUEUE}"
COMMON_ENV+=",JUHACCHU_WORKER_URL=${WORKER_URL},JUHACCHU_TASKS_INVOKER_EMAIL=${TASKS_INVOKER_SA}"
# AI は Vertex AI の Gemini（モデル・場所は Settings の既定。global）。canned は手元だけ
COMMON_ENV+=",JUHACCHU_LLM=vertex"
# db-f1-micro の接続数（約25）を超えないよう、インスタンス数 × 同時リクエスト数を小さく保つ
COMMON_FLAGS=(--image="$IMAGE" --region="$REGION" --add-cloudsql-instances="$INSTANCE_CONNECTION_NAME"
  --set-env-vars="$COMMON_ENV" --cpu=1 --min-instances=0 --max-instances=2 --quiet)

# ---- worker（OIDC のみ。tasks-invoker-sa と scheduler-sa だけが呼べる） --------------
# 読取は 30 ページまでの画像を前処理して持つので、メモリを多めにし、同時に受けるのは2つまでにする
# （キュー pipeline の同時配信 4 = 2台 × 2。setup.sh）
if want worker; then
  log "deploy worker"
  gcloud run deploy worker "${COMMON_FLAGS[@]}" --memory=2Gi --concurrency=2 \
    --service-account="$WORKER_SA" --no-allow-unauthenticated --timeout=600 \
    --set-secrets="JUHACCHU_DATABASE_URL=${SECRET_APP_DB_URL}:latest" \
    --command=uvicorn --args=--factory,juhacchu.main:worker_app,--host,0.0.0.0,--port,8080
  for sa in "$TASKS_INVOKER_SA" "$SCHEDULER_SA"; do
    gcloud run services add-iam-policy-binding worker --region="$REGION" \
      --member="serviceAccount:$sa" --role=roles/run.invoker >/dev/null
  done
fi

# ---- api（認証はアプリで行う。リクエストの大きさの上限は HTTP/1 で 32MB なので 20MB の
#      アップロードは通る） ------------------------------------------------------
if want api; then
  log "deploy api"
  gcloud run deploy api "${COMMON_FLAGS[@]}" --memory=512Mi --concurrency=5 \
    --service-account="$API_SA" --allow-unauthenticated --timeout=120 \
    --set-secrets="JUHACCHU_DATABASE_URL=${SECRET_APP_DB_URL}:latest,FIREBASE_WEB_API_KEY=${SECRET_WEB_API_KEY}:latest"
fi

# ---- 見回り（毎分 POST /internal/sweep、OIDC） --------------------------------
if want scheduler; then
  log "scheduler job $SCHEDULER_JOB"
  JOB_FLAGS=(--location="$REGION" --schedule="* * * * *" --time-zone=Etc/UTC
    --uri="${WORKER_URL}/internal/sweep" --http-method=POST
    --oidc-service-account-email="$SCHEDULER_SA" --oidc-token-audience="$WORKER_URL"
    --attempt-deadline=120s)
  if gcloud scheduler jobs describe "$SCHEDULER_JOB" --location="$REGION" >/dev/null 2>&1; then
    gcloud scheduler jobs update http "$SCHEDULER_JOB" "${JOB_FLAGS[@]}" >/dev/null
  else
    gcloud scheduler jobs create http "$SCHEDULER_JOB" "${JOB_FLAGS[@]}" >/dev/null
  fi
fi

# ---- Firebase（Firestore のルールと、apps/web の本物版） ----------------------------
# 画面は API を同じ場所の /api で呼ぶ（firebase.json の rewrites で Cloud Run の api へ中継）。
# Web の API キーは公開前提のキー（Browser key）だが、画面やログには出さない（環境変数で渡す）。
if want web; then
  log "build apps/web (live) and deploy firestore rules + hosting"
  VITE_DATA_SOURCE=live VITE_API_BASE_URL=/api \
    VITE_FIREBASE_API_KEY="$(secret_value "$SECRET_WEB_API_KEY")" \
    VITE_FIREBASE_PROJECT_ID="$PROJECT_ID" VITE_FIREBASE_AUTH_DOMAIN="${PROJECT_ID}.firebaseapp.com" \
    pnpm --dir "${REPO_ROOT}/apps/web" build
  (cd "$REPO_ROOT" && firebase deploy --only firestore:rules,hosting --project "$PROJECT_ID" --non-interactive)
fi

log "deployed: api=${API_URL} worker=${WORKER_URL} hosting=https://${PROJECT_ID}.web.app"
