# infra/deploy — Google Cloud と Firebase への配置

受発注AIのバックエンド（`api`・`worker`）と画面（`apps/web`）を、1つの Google Cloud プロジェクト
（Firebase を追加したもの）に置くためのスクリプト。設定は `config.sh`（環境変数で上書きできる）。

| ファイル | 役割 |
| --- | --- |
| `config.sh` | プロジェクトID・リージョン・リソース名・共通の関数。秘密は書かない |
| `setup.sh` | 1回だけ実行する土台づくり（何度実行してもよい。あるものは飛ばす） |
| `bootstrap_db.py` | `setup.sh` から呼ぶ。DB ユーザー3つ・`vector` 拡張・権限を整え、確かめる |
| `deploy.sh` | イメージの作成 → マイグレーション → worker → api → 見回り → Firebase |
| `create_tenant.sh` | 会社と最初の admin を作る（`juhacchu.tenants.cli` を operator で実行） |
| `load_masters.sh` | 取引先・品番マスタを CSV から入れる（`juhacchu.tenants.cli load-masters` を operator で実行） |
| `smoke.sh` / `smoke_user.py` | 本物の通しの確認（アップロード → Firestore で `awaiting_approval`、最後にパスワード設定のリンクの形） |
| `check_action_link.py` | パスワード設定のリンクの `apiKey` が空でなく、いまある API キーを指すかを確かめる（送らない・表示しない） |

## 前提

- `gcloud auth login`・`gcloud auth application-default login`・`firebase login` 済み。
- `gcloud components install cloud-sql-proxy`（手元から Cloud SQL に Auth Proxy でつなぐ）。
- `uv`・`pnpm`・`jq`。
- スクリプトは `CLOUDSDK_CORE_PROJECT` と `GOOGLE_CLOUD_QUOTA_PROJECT` をこのプロジェクトに
  固定して動く。gcloud の既定のプロジェクトや、ほかのプロジェクトには触らない。

## 手順

```bash
gcloud projects create order-management-agent-26 --name="Juhacchu AI"   # 組織・フォルダなし
BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX infra/deploy/setup.sh
infra/deploy/deploy.sh
infra/deploy/create_tenant.sh --name 大阪精機 --admin-email <admin のメール>
infra/deploy/load_masters.sh --tenant-id <会社ID> \
    --customers data/samples/customers.csv --products data/samples/products.csv
OWNER_EMAIL=<admin のメール> infra/deploy/smoke.sh --prepare   # 2回目以降は smoke.sh だけ
```

`deploy.sh` は段階を選べる: `deploy.sh build migrate worker api scheduler web` のうち必要なもの。
build を飛ばすと Artifact Registry の最新のイメージを使う。

## 取引先・品番マスタを入れる（`load_masters.sh`）

段2では画面からマスタを登録できない（`PUT /customers`・`PUT /products` は段3まで 501）。本番の会社には
運営者がこのスクリプトで入れる。`--tenant-id` は `create_tenant.sh` が出した `tenant_id`。

```bash
infra/deploy/load_masters.sh --tenant-id <会社ID> --customers customers.csv --products products.csv
# customers: 3 (new 3, updated 0)
# products: 5 (new 5, updated 0)
```

- 取引先の CSV: 見出し `code,name[,fax,email]`。品番の CSV: 見出し `code,name,unit,unit_price,kind[,lead_time_days]`
  （`kind` は `stock` か `make_to_order`。`unit_price`・`lead_time_days` は空でもよい）。列の順は問わない。
- 文字コードは UTF-8（BOM 付きも可）か Shift_JIS（Excel の既定）。
- (会社, `code`) で上書きし、CSV に無い行は残す（消さない）。片方の CSV だけでもよい。
- すべての行を先に確かめ、誤りがあれば `products 4行目: kind は stock か make_to_order にしてください（parts）`
  のように行番号付きでまとめて出し、**何も書かずに**終わる（終了コード 1）。
- 見本: `data/samples/customers.csv`・`data/samples/products.csv`（架空の会社と品目）。
- 手元（`scripts/dev.py` の DB）では、`OPERATOR_DATABASE_URL=... uv run python -m juhacchu.tenants.cli load-masters ...`
  を `services/backend` で実行する。

## 置かれるもの

| 種類 | 名前 | 要点 |
| --- | --- | --- |
| Cloud Run | `api` | `--allow-unauthenticated`（認証はアプリで Firebase の ID トークン）。SA `api-sa` |
| Cloud Run | `worker` | `--no-allow-unauthenticated`。`run.invoker` は `tasks-invoker-sa` と `scheduler-sa` だけ。SA `worker-sa` |
| Cloud Tasks | `pipeline` | maxAttempts=5（= `Settings.max_task_attempts`）、minBackoff=10s、maxBackoff=300s、maxDoublings=4、maxConcurrentDispatches=10（worker の 2台 × 同時5）。queue.yaml は使わない |
| Cloud Scheduler | `sweep` | 毎分 `POST /internal/sweep`、OIDC（`scheduler-sa`、audience = worker の URL） |
| Cloud SQL | `juhacchu-db` / DB `juhacchu` | PostgreSQL 17、Enterprise、`db-f1-micro`、SSD 10GB。承認済みネットワークなし・クライアント証明書必須（コネクタ経由のみ） |
| Cloud Storage | `<project>-documents` | 均一アクセス・公開アクセス防止。`api-sa`・`worker-sa` に objectAdmin |
| Artifact Registry | `juhacchu`（docker） | イメージ `backend` |
| Firestore | `(default)` | ネイティブモード、`asia-northeast1`。ルールは `infra/firestore/firestore.rules` |
| Firebase Auth | Identity Platform | メール/パスワードのみ、自分での登録は無効（`client.permissions.disabledUserSignup=true`） |
| Firebase Hosting | `<project>.web.app` | `apps/web/dist`（fixture 版） |
| Secret Manager | `db-*-password`、`app-database-url`、`firebase-web-api-key`、`smoke-admin-password` | 値は画面にもリポジトリにも出さない |
| Firebase Web アプリ | `juhacchu-web` | その API キー（"Browser key (auto created by Firebase)"）を `firebase-web-api-key` に入れる |
| API キー | Browser key (auto created by Firebase) | `FIREBASE_WEB_API_KEY`（api の `sendOobCode`、smoke の `signInWithPassword`）。Web アプリの設定に入る公開前提のキー。使える API を identitytoolkit・securetoken・firestore・firebaseinstallations に制限。**HTTP リファラーの制限はまだ付けない**（api＝サーバーからも呼ぶため。付けると 403）。画面とサーバーでキーを分けるときに付ける |
| API キー | `juhacchu-server-identitytoolkit`（このプロジェクトだけ。新しい setup では作らない） | アプリからは使わない。ただし Identity Toolkit の設定 `client.apiKey`（読み取り専用）がこのキーを指しており、パスワード設定のリンクの `apiKey` に入る。**消さない**（消すとリンクの `apiKey` が空になり、「The selected page mode is invalid」になる。初回の配置で実際に起きた） |

サービスアカウントの権限（最小）:

- `api-sa`: `cloudsql.client`・`datastore.user`・`firebaseauth.admin`（招待）、バケットの objectAdmin、
  キュー `pipeline` の `cloudtasks.enqueuer`、`tasks-invoker-sa` の `serviceAccountUser`、
  シークレット `app-database-url`・`firebase-web-api-key` の読み取り。
- `worker-sa`: `cloudsql.client`・`datastore.user`、バケットの objectAdmin、キューの enqueuer、
  `tasks-invoker-sa` の `serviceAccountUser`、シークレット `app-database-url` の読み取り。
- `tasks-invoker-sa`・`scheduler-sa`: worker の `run.invoker` だけ。
- 鍵ファイル（JSON キー）は作らない。Cloud Run に付けた SA の ADC を使う。

## DB ユーザー

`bootstrap_db.py` が `postgres`（Cloud SQL の組み込みの管理ユーザー）で `CREATE ROLE` する。
`gcloud sql users create` は使わない（作ったユーザーが `cloudsqlsuperuser` のメンバーになるため）。

- `juhacchu_migrator`: テーブルの持ち主。`deploy.sh migrate` は**このユーザーで直接ログイン**して
  `alembic upgrade head` を実行する。`postgres` などから `SET ROLE juhacchu_migrator` しない
  （tenants の SELECT ポリシー `session_user <> current_user` が、migrator のメンバーに全社の行を
  見せてしまうため）。`createrole_self_grant = ''` で作るので、`postgres` は migrator に
  SET・INHERIT を持たない（ADMIN だけ。PG16 以降の仕様）。
- `juhacchu_app`: api・worker。`BYPASSRLS` なし、`public` に `CREATE` なし、migrator のメンバーではない、
  `cloudsqlsuperuser` のメンバーでもない（`bootstrap_db.py` が毎回確かめ、違えば失敗する）。
- `juhacchu_operator`: `BYPASSRLS`。手元の CLI（`create_tenant.sh`・`load_masters.sh`・`smoke.sh --prepare`）だけで使う。

## 注意

- パスワード設定のメールのリンク（`https://<project>.firebaseapp.com/__/auth/action?mode=resetPassword&...&apiKey=...`）
  の `apiKey` は、プロジェクトの API キーのうち Identity Toolkit が選んだもの（設定の `client.apiKey`）。
  API キーを消す前に `smoke.sh` の最後の確認（`check_action_link.py`）が通ることを確かめる。

- Cloud Run のリクエストの大きさの上限は HTTP/1 で 32MB。アップロードの上限 20MB は通る。
- `db-f1-micro` の接続数は約25。api・worker とも `--max-instances=2 --concurrency=5` にして、
  接続の総数がそれを超えないようにしている。台数を増やすときはティアを上げる。

## 確認の記録

### 2026-12-01 初回の配置（プロジェクト `order-management-agent-26`、`asia-northeast1`）

- `setup.sh` を2回続けて実行し、2回目はすべて「(skip)」で終わることを確かめた（冪等）。
- `bootstrap_db.py` の確かめ:

  ```
  role | bypassrls | super | createrole | create_on_public | in_migrator | in_cloudsqlsuperuser
  juhacchu_app | False | False | False | False | False | False
  juhacchu_migrator | False | False | False | True | True | False
  juhacchu_operator | True | False | False | False | False | False
  members of juhacchu_migrator (member, admin, inherit, set): []
  vector extension: ('0.8.7',)
  ```

  Cloud SQL の `postgres` は `CREATE ROLE ... BYPASSRLS` を実行できた（PostgreSQL 17、Enterprise）。
- 本番の DB で、`juhacchu_app` は会社を設定しないと tenants・orders が0行、`list_tenant_ids()` は
  1社を返す。`juhacchu_migrator` で直接つなぐと tenants は0行、`list_tenant_ids()` も0行（設計どおり）。
- 自分での登録: `accounts:signUp` は `ADMIN_ONLY_OPERATION` で拒否される。
- worker を認証なしで呼ぶと 403、api の `POST /documents` をトークンなしで呼ぶと 401。
- Cloud Scheduler の `sweep` は毎分 200（OIDC が通る）。
- `create_tenant.sh --name 大阪精機 --admin-email <admin>` → `tenant_id=3471a488-…`。
  `sendOobCode`（パスワード設定のメール）は成功（HTTP 200）。

### smoke.sh

```
signed in as smoke-admin@example.com (tenant 3471a488-f09f-4d56-8ee0-7ea4da3abfe3)
uploaded: {"document_id":"2faf6a9c-…","order_id":"4d4c8e11-…","receipt_no":1,"duplicate":false}
  1s status=processing
  4s status=queued
  6s status=awaiting_approval
OK awaiting_approval in 6s (order 4d4c8e11-816d-4ebf-8b9d-c30f99932f7b)
```

### worker の停止の確認（手で）

`smoke.sh` のアップロードの直後に `gcloud run services delete worker` で worker を消し、
`deploy.sh worker` で作り直した。

| 時刻（UTC） | できごと |
| --- | --- |
| 07:18:33 | アップロード。worker（`worker-00001-mqs`）が intake を 200 で処理 |
| 07:18:34 | extraction を 200 で処理（次の matching のタスクが登録される） |
| 07:18:33〜37 | worker のサービスを削除（matching の配信は失敗し、Cloud Tasks が再試行を待つ） |
| 07:18:51〜19:15 | `deploy.sh worker` で作り直し（新しいリビジョン `worker-00001-nlp`、`run.invoker` を付け直し） |
| 07:19:02 | 見回り（sweep）が新しいリビジョンで 200 |
| 07:19:05 | Cloud Tasks の再試行で matching が 200（初回から約30秒。最小の待ち 10s → 20s のとおり） |
| 07:19:08〜09 | allocation・reply が 200 |

結果: `OK awaiting_approval in 38s (order 89ea16f0-5e20-4917-a275-33acdc09f668)`。worker が
いない間の配信は Cloud Tasks の再試行で吸収され、注文は最後まで進んだ。

段階の処理が何もしない版（passthrough）なので1リクエストが数ミリ秒で終わり、削除は段階と段階の
間に当たった。「処理の途中（引継ぎの期限が残っている間）に止まる」場合の回復（期限切れを見回りが
試行番号 +1 で登録し直す）は、手元の `tests/test_crash_recovery.py` で確かめている。本物の
読取（段2）が入ったら、処理中の停止をもう一度ここで確かめる。

### 2026-12-01 パスワード設定のリンクの apiKey が空だった

- 届いたメールのリンクが `...&apiKey=&lang=en` で、Firebase の既定の処理画面が
  「The selected page mode is invalid」になった。
- 原因（推定）: リンクの `apiKey` は Identity Toolkit の設定 `client.apiKey` から入る。初回の配置で
  最初に作ったサーバー用キーを（ログに値が出たため）すぐ消して作り直しており、メールを送った時点で
  `client.apiKey` が消えたキーを指していた。いまは作り直したキー（`juhacchu-server-identitytoolkit`）を
  指している（値のハッシュで確認）。
- 対応: Firebase の Web アプリ `juhacchu-web` を作り、`FIREBASE_WEB_API_KEY` をその Browser key に
  した（API を4つに制限、リファラー制限なし）。サーバー用キーは `client.apiKey` が指すので消さずに残す。
- 確認: Admin SDK で smoke 用 admin のリンクを作り（送らない）、`apiKey` が空でなく、いまある
  キーを指すことを確かめた。本物の admin には、デプロイ済みの api の招待（`POST /users/invite`）で
  パスワード設定のメールを送り直した（HTTP 201 ＝ `sendOobCode` 成功）。

