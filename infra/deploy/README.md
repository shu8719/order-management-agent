# infra/deploy — Google Cloud と Firebase への配置

受発注AIのバックエンド（`api`・`worker`）と画面（`apps/web`）を、1つの Google Cloud プロジェクト
（Firebase を追加したもの）に置くためのスクリプト。設定は `config.sh`（環境変数で上書きできる）。

| ファイル | 役割 |
| --- | --- |
| `config.sh` | プロジェクトID・リージョン・リソース名・共通の関数。秘密は書かない |
| `setup.sh` | 1回だけ実行する土台づくり（何度実行してもよい。あるものは飛ばす）。`setup.sh db` は DB の部分（`bootstrap_db.py`）だけ |
| `bootstrap_db.py` | `setup.sh` から呼ぶ。DB ユーザー3つ・`vector` 拡張・権限を整え、確かめる |
| `deploy.sh` | イメージの作成 → マイグレーション → worker → api → 見回り → Firebase |
| `create_tenant.sh` | 会社と最初の admin を作る（`juhacchu.tenants.cli` を operator で実行） |
| `load_masters.sh` | 取引先・品番マスタ・在庫・入荷予定を CSV から入れる（`juhacchu.tenants.cli load-masters` を operator で実行） |
| `smoke.sh` / `smoke_user.py` | 本物の通しの確認（毎回新しいダミー注文書を1枚作り、Hosting の `/api` 経由でアップロード → 本物の Gemini・埋め込みで `awaiting_approval` か `needs_review` → `needs_review` なら版番号付きで承認して再開（最大4回）→ 最終承認 → CSV 出力 → 注文の明細の数の行、最後にパスワード設定のリンクの形）。在庫の数は成否に関わらない |
| `smoke_stage_runs.py` | `smoke.sh` から呼ぶ。注文の段階の記録（`stage_runs` のモデル・トークン数・時間）、照合の決め方ごとの行数、仮引当の数、回答の下書きの件名を出す（operator で読むだけ） |
| `smoke_import.py` | 手で実行する。見本の会社で在庫表（`data/samples/inventory-sheets/` など）を取り込み → 差分 → 未反映の出力をすべて選んで反映 → 在庫と仮引当の変化・2回目の反映が 409 になることを確かめる（引数は在庫表のパス。秘密は表示せず、失敗したら 1 で終わる）。未反映の出力すべての仮引当を片付けるので、デモ用の会社でだけ使い、`smoke.sh` には入れない |
| `check_models.py` | `Settings` のモデル ID と場所（`intake_model`・`extraction_model`・`reply_model`・`llm_location`、埋め込みは `embedding_model`・`embedding_location`（空なら `llm_location`）・`embedding_batch_size`）で、Vertex AI の Gemini を1回ずつ呼べるかを手元の ADC で確かめる。埋め込みは2文を `embedding_batch_size` 件ずつ・task 付きで呼び、768 次元かとトークン数（無ければ `WARN`）を見る |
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
    --customers data/samples/customers.csv --products data/samples/products.csv \
    --inventory data/samples/inventory.csv --inbound data/samples/inbound.csv     # smoke の前提
OWNER_EMAIL=<admin のメール> infra/deploy/smoke.sh --prepare   # 2回目以降は smoke.sh だけ
```

`deploy.sh` は段階を選べる: `deploy.sh build migrate worker api scheduler web` のうち必要なもの。
build を飛ばすと Artifact Registry の最新のイメージを使う。

**デプロイの順: backend（migrate・worker・api）を先に、web を後に**。段階を分けて配るときも、web だけを
先に配らない。新しい web を古い backend に向けると、画面が古い API に無い項目を読む（例: 段4の web を
段3の api に向けると、設定の画面の「照合の1位と2位の差」の欄が NaN になる。段3の api は
`review_criteria.match_margin_min` を返さないため）。`deploy.sh` を段階を省かずに流すと、この順になる。

モデル ID を変える・確かめるとき（Vertex AI API を有効にした後）:

```bash
source infra/deploy/config.sh
uv run --project services/backend python infra/deploy/check_models.py   # 既定は Settings の値
# project=order-management-agent-26 location=global
# OK   intake gemini-3.1-flash-lite -> model=gemini-3.1-flash-lite in=1220 out=26 value={...}
# OK   extraction gemini-3.5-flash -> model=gemini-3.5-flash in=1220 out=209 value={...}
# OK   reply gemini-3.1-flash-lite -> model=gemini-3.1-flash-lite in=134 out=100 subject=... body_chars=114
# OK   embedding gemini-embedding-001 -> texts=2 calls=1 dimensions=768 in=25
```

`gemini-embedding-001` は `global` に無い（404）。埋め込みの場所は `Settings.embedding_location`
（既定 `asia-northeast1`）。変えるときは `--embedding-location`・`--embedding-batch-size` で試してから
`Settings` の既定を直す。

## 取引先・品番・在庫・入荷予定を入れる（`load_masters.sh`）

段2では画面からマスタを登録できない（`PUT /customers`・`PUT /products` は段3まで 501）。本番の会社には
運営者がこのスクリプトで入れる。`--tenant-id` は `create_tenant.sh` が出した `tenant_id`。

```bash
infra/deploy/load_masters.sh --tenant-id <会社ID> --customers customers.csv --products products.csv \
    --inventory inventory.csv --inbound inbound.csv
# customers: 5 (new 5, updated 0)
# products: 20 (new 20, updated 0)
# inventory: 14 (new 14, updated 0)
# inbound: 5 (new 5, updated 0)
```

- 取引先の CSV: 見出し `code,name[,fax,email]`。品番の CSV: 見出し `code,name,unit,unit_price,kind[,lead_time_days]`
  （`kind` は `stock` か `make_to_order`。`unit_price`・`lead_time_days` は空でもよい）。列の順は問わない。
- 文字コードは UTF-8（BOM 付きも可）か Shift_JIS（Excel の既定）。
- (会社, `code`) で上書きし、CSV に無い行は残す（消さない）。どの CSV だけでもよい。
- すべての行を先に確かめ、誤りがあれば `products 4行目: kind は stock か make_to_order にしてください（parts）`
  のように行番号付きでまとめて出し、**何も書かずに**終わる（終了コード 1）。
- 在庫の CSV（`--inventory`）: 見出し `code,on_hand,as_of`。品番は `code` で引く（その会社のマスタにあるもの。
  同じ呼び出しの `--products` に入れたものも可）。`on_hand` は 0 以上の整数、`as_of` は日付か日時
  （日付だけなら日本時間の0時。時刻帯の無い日時も日本時間として読む）。(会社, 品番) で上書きし、CSV に無い品番の在庫は残す。
- 入荷予定の CSV（`--inbound`）: 見出し `code,date,quantity`。`date` は `YYYY-MM-DD`、`quantity` は 1 以上。
  **その会社の入荷予定を、この CSV の内容に入れ直す**（CSV に無い行は消える）。同じ (`code`, `date`) が
  重なったときは後の行の数量。
- 4つのうちどれか1つ以上を渡す。在庫・入荷予定も、誤りがあれば行番号付き（`inventory 3行目: 品番 P-404 は
  マスタにありません`）で出して何も書かない。
- 見本: `data/samples/` の `customers.csv`・`products.csv`・`inventory.csv`・`inbound.csv`（架空の会社と品目）。
- 手元（`scripts/dev.py` の DB）では、`OPERATOR_DATABASE_URL=... uv run python -m juhacchu.tenants.cli load-masters ...`
  を `services/backend` で実行する。

## 置かれるもの

| 種類 | 名前 | 要点 |
| --- | --- | --- |
| Cloud Run | `api` | `--allow-unauthenticated`（認証はアプリで Firebase の ID トークン）。SA `api-sa`。512Mi・同時5・最大2台 |
| Cloud Run | `worker` | `--no-allow-unauthenticated`。`run.invoker` は `tasks-invoker-sa` と `scheduler-sa` だけ。SA `worker-sa`。2Gi・同時2・最大2台（読取は全ページの画像を前処理して持つ）。`JUHACCHU_LLM=vertex` |
| Cloud Tasks | `pipeline` | maxAttempts=5（= `Settings.max_task_attempts`）、minBackoff=10s、maxBackoff=300s、maxDoublings=4、maxConcurrentDispatches=4（worker の 2台 × 同時2）。queue.yaml は使わない |
| Vertex AI | Gemini（`global`）・埋め込み（`asia-northeast1`） | 受付 `gemini-3.1-flash-lite`、読取 `gemini-3.5-flash`、回答 `gemini-3.1-flash-lite`、照合の埋め込み `gemini-embedding-001`（768 次元、1回に100文まで）（`Settings` の既定）。worker から ADC で呼ぶ |
| Cloud Scheduler | `sweep` | 毎分 `POST /internal/sweep`、OIDC（`scheduler-sa`、audience = worker の URL） |
| Cloud SQL | `juhacchu-db` / DB `juhacchu` | PostgreSQL 17、Enterprise、`db-f1-micro`、SSD 10GB。承認済みネットワークなし・クライアント証明書必須（コネクタ経由のみ） |
| Cloud Storage | `<project>-documents` | 均一アクセス・公開アクセス防止。`api-sa`・`worker-sa` に objectAdmin |
| Artifact Registry | `juhacchu`（docker） | イメージ `backend` |
| Firestore | `(default)` | ネイティブモード、`asia-northeast1`。ルールは `infra/firestore/firestore.rules` |
| Firebase Auth | Identity Platform | メール/パスワードのみ、自分での登録は無効（`client.permissions.disabledUserSignup=true`） |
| Firebase Hosting | `<project>.web.app` | `apps/web/dist`（本物版。`VITE_DATA_SOURCE=live`・`VITE_API_BASE_URL=/api`）。`/api/**` は Cloud Run の `api` へ中継（`firebase.json` の rewrites）、ほかは `index.html` |
| Secret Manager | `db-*-password`、`app-database-url`、`firebase-web-api-key`、`smoke-admin-password` | 値は画面にもリポジトリにも出さない |
| Firebase Web アプリ | `juhacchu-web` | その API キー（"Browser key (auto created by Firebase)"）を `firebase-web-api-key` に入れる |
| API キー | Browser key (auto created by Firebase) | `FIREBASE_WEB_API_KEY`（api の `sendOobCode`、smoke の `signInWithPassword`）。Web アプリの設定に入る公開前提のキー。使える API を identitytoolkit・securetoken・firestore・firebaseinstallations に制限。**HTTP リファラーの制限はまだ付けない**（api＝サーバーからも呼ぶため。付けると 403）。画面とサーバーでキーを分けるときに付ける |
| API キー | `juhacchu-server-identitytoolkit`（このプロジェクトだけ。新しい setup では作らない） | アプリからは使わない。ただし Identity Toolkit の設定 `client.apiKey`（読み取り専用）がこのキーを指しており、パスワード設定のリンクの `apiKey` に入る。**消さない**（消すとリンクの `apiKey` が空になり、「The selected page mode is invalid」になる。初回の配置で実際に起きた） |

サービスアカウントの権限（最小）:

- `api-sa`: `cloudsql.client`・`datastore.user`・`firebaseauth.admin`（招待）、バケットの objectAdmin、
  自分自身への `iam.serviceAccountTokenCreator`（ページ画像の署名付き URL を IAM の signBlob で作る）、
  キュー `pipeline` の `cloudtasks.enqueuer`、`tasks-invoker-sa` の `serviceAccountUser`、
  シークレット `app-database-url`・`firebase-web-api-key` の読み取り。
- `worker-sa`: `cloudsql.client`・`datastore.user`・`aiplatform.user`（Gemini）、バケットの objectAdmin、キューの enqueuer、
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

## 確定した注文の仮引当（デモ・smoke を繰り返すとき）

確定した注文（CSV を出力した注文も）の仮引当は、在庫の取り込みで「反映済みの CSV 出力」を選ぶまで
残る（それまで在庫を押さえ続ける）。デモや `smoke.sh` を同じ会社で繰り返すと、引当できる数が減り続け、
在庫係が「在庫が足りません」で止まるようになる。

**正式な戻し方は在庫の取り込み**（段5）。画面の在庫の「取り込み」で、在庫表を上げ、差分を確かめ、
未反映の CSV 出力を選んで反映する。選んだ出力の注文の仮引当だけが片付き、在庫数は表の値になる。
手で確かめるなら `smoke_import.py <在庫表のパス>`（デモ用の会社でだけ。未反映の出力をすべて選ぶ）:

```sh
uv run --project services/backend python infra/deploy/smoke_import.py data/samples/inventory-sheets/zaiko-utf8.csv
```

**予備（取り込みが使えないとき）**: デモ用の会社でだけ、次の SQL で確定した注文の仮引当を戻す
（最終承認待ちなど、確定していない注文の仮引当は残す）。この SQL は在庫数を変えず、CSV 出力の
「反映済み」の印も付けない。Cloud SQL Auth Proxy（`config.sh` の `start_proxy`、`127.0.0.1:15432`）を
立て、`juhacchu_operator`（パスワードは Secret Manager の `db-operator-password`）で psql から
つなぐ。本番の会社では使わない。

```sql
-- juhacchu_operator（BYPASSRLS）で実行する。:'tenant' はデモ用の会社の ID（psql -v tenant=<uuid>）
UPDATE allocations SET cleared_at = now()
 WHERE tenant_id = :'tenant' AND cleared_at IS NULL
   AND order_id IN (SELECT id FROM orders WHERE tenant_id = :'tenant' AND status = 'confirmed');
```

## 注意

- パスワード設定のメールのリンク（`https://<project>.firebaseapp.com/__/auth/action?mode=resetPassword&...&apiKey=...`）
  の `apiKey` は、プロジェクトの API キーのうち Identity Toolkit が選んだもの（設定の `client.apiKey`）。
  API キーを消す前に `smoke.sh` の最後の確認（`check_action_link.py`）が通ることを確かめる。

- Cloud Run のリクエストの大きさの上限は HTTP/1 で 32MB。アップロードの上限 20MB は通る。
- `db-f1-micro` の接続数は約25。api は `--max-instances=2 --concurrency=5`、worker は
  `--max-instances=2 --concurrency=2` にして、接続の総数がそれを超えないようにしている。台数を増やす
  ときはティアを上げる。worker の同時の数を変えたら、キューの maxConcurrentDispatches（setup.sh）も合わせる。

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


### 2026-12-03 段2の配置（Vertex AI・Hosting の /api 中継）

- `setup.sh` の足した部分だけを実行: `aiplatform.googleapis.com` を有効化、`worker-sa` に
  `roles/aiplatform.user`、`api-sa` に自分自身への `roles/iam.serviceAccountTokenCreator`、
  キュー `pipeline` の同時配信を 4 に。
- `check_models.py`（既定の値のまま）: `global` で `gemini-3.1-flash-lite`・`gemini-3.5-flash` とも答えた。
- `deploy.sh`（すべて）: マイグレーションは `0004 (head)`。worker 2Gi・同時2、api 512Mi・同時5。
  画面は本物版を Hosting に。
- `load_masters.sh` で、smoke 用の admin の会社（`3471a488-…`）に見本の取引先3社・品番5件を入れた（段3で5社・20件・在庫14・入荷予定5に広げた。入れ直すときは4つの CSV を渡す）。

`smoke.sh`（Hosting の `/api` 経由・本物の Gemini）:

```
signed in as smoke-admin@example.com (tenant 3471a488-f09f-4d56-8ee0-7ea4da3abfe3)
api via https://order-management-agent-26.web.app/api: healthy
uploaded: {"document_id":"2321343b-…","order_id":"b1b498ae-…","receipt_no":6,"duplicate":false}
  3s status=queued
  5s status=processing
  7s status=queued
  16s status=processing
  27s status=awaiting_approval
OK awaiting_approval in 27s (order b1b498ae-6822-45aa-ac6d-34104c020827)
{"customer":"架空機械株式会社","order_number":"KK-2026-1203-01","requested_date":"2026-12-18","review_reasons":[],"lines":[…3行…]}
page image URL: HTTP 200
  approved: outcome=confirmed version=12
export: {"id":"3da128e9-…","order_count":1,"encoding":"shift_jis"}
OK awaiting_approval -> confirmed -> exported: CSV has 3 rows for receipt 6 (30s)

stage | attempt | outcome | model | input_tokens | output_tokens | duration_ms
intake | 1 | committed | gemini-3.1-flash-lite | 1471 | 26 | 2927
extraction | 1 | committed | gemini-3.5-flash | 2000 | 1230 | 8517
matching | 1 | committed | - | - | - | 240
allocation | 1 | committed | - | - | - | 515
reply | 1 | committed | - | - | - | 232
```

大きなファイル: 18,890,144 バイト（4ページ）の PDF を Hosting の `/api/documents` へ送り、
HTTP 201（約28秒）。受付は「注文書以外」「取引先を特定できない」で `needs_review` になり、確認用の
アップロードなので差し戻した。Hosting の中継は大きさでは断らなかった（CORS への切り替えはしていない）。

### 2026-12-04 段3の配置（pgvector・照合係・在庫係・回答係）

- `check_models.py`（既定の値）: `global` で受付・読取・回答（`gemini-3.1-flash-lite`）が答えた。
  埋め込み `gemini-embedding-001` は `global` で 404 NOT_FOUND。`asia-northeast1`・`us-central1` では
  2文を1回（`embedding_batch_size` 100）でも1文ずつでも 768 次元・トークン数 25 が返った。
  `Settings.embedding_location` の既定を `asia-northeast1` にした（deploy.sh の環境変数は足していない）。
- `setup.sh db`（`bootstrap_db.py` を `postgres` で）: ロール3つは変わらず、`vector extension: ('0.8.7',)`。
- `deploy.sh build migrate worker api web`: マイグレーションは `juhacchu_migrator` で `0007 (head)`。
  worker `worker-00005-m98`、api `api-00006-lj7`、画面は Hosting に。見回りのジョブは変えていない。
- `load_masters.sh`（smoke 用の admin の会社 `3471a488-…` に4つの CSV）:
  customers 5 (new 2, updated 3)・products 20 (new 15, updated 5)・inventory 14 (new 14)・inbound 5 (new 5)。
  在庫は初めて入れたので、確定した注文の仮引当を戻す SQL は使っていない。

`smoke.sh`（Hosting の `/api` 経由・本物の Gemini と埋め込み。ダミー注文書 seed 1796317136、11行、品番欄の印字5行）:

```
uploaded: {...,"receipt_no":9,"duplicate":false}
  3s status=queued … 23s status=needs_review          # 在庫係: 2・5・8行目が在庫不足
  approved: outcome=resumed version=11 reply_date_edits=3
  26s status=processing
  30s status=awaiting_approval
  approved: outcome=confirmed version=13 reply_date_edits=0
OK needs_review -> confirmed -> exported: CSV has 11 rows for receipt 9 (32s)

stage | attempt | outcome | model | input_tokens | output_tokens | duration_ms
intake | 1 | committed | gemini-3.1-flash-lite | 1496 | 34 | 3955
extraction | 1 | committed | gemini-3.5-flash | 3092 | 3035 | 10648
matching | 1 | committed | gemini-embedding-001 | 291 | 0 | 1808
allocation | 1 | committed | - | - | - | 451
reply | 1 | committed | gemini-3.1-flash-lite | 829 | 523 | 2837
matching (last committed, attempt 1): {'code': 5, 'name': 5, 'vector': 1} of 11 lines, embed_calls=2
allocations: active=6 (quantity 1079), cleared=0
reply draft: yes (653 chars), first line: 件名: ご注文請書（注文番号：C001-20261220-12F1AF-001）
```

11行すべてで、決まった品番と数量が正解 JSON と一致した（同じ seed で作り直して比べた）。

### 2026-12-04 段5の配置（在庫の取り込み・読み誤りへの守り）

事前の確認（`juhacchu_operator` で Cloud SQL Auth Proxy 経由、読むだけ）: 会社 1つ（見本の会社）で
`settings` の `inventory_column_map` は未設定（既定で読む。500 にならない）、`reflected_in_import_id` が
入った出力は 0（0008 の外部キーは空で通る）、`server_encoding` UTF8・PostgreSQL 17.11（注文番号の
NFKC の正規化の問い合わせが使える）。

- `deploy.sh build migrate worker api`、続けて `deploy.sh web`（backend を先に、画面を後に）。イメージ
  `backend:bfbbf4d-20261204042632`（Cloud Build 成功、1分48秒）。マイグレーションは `juhacchu_migrator`
  で `0008 (head)`。worker `worker-00007-rkf`、api `api-00008-m5z`、画面は Hosting に。

`smoke_import.py`（見本の会社、`smoke-admin@example.com`、`data/samples/inventory-sheets/zaiko-utf8.csv`）:

```
exports: 3 (unreflected 3, orders 3)
upload: 200
draft: rows 14 changed 8 unreadable 0 unknown ['P-1007', ... 'P-1012']
before apply: inventory and provisional unchanged
apply: 200 / status: applied reflected exports: 3
apply twice: 409 version_conflict
total provisional: 1079 -> 0
unreflected exports after: 0
```

- 在庫（on_hand）が変わった品番: P-1002 3000→2970、P-1004 450→445、P-1005 2200→2240、P-2001 120→132、
  P-2002 60→58、P-2004 300→307、P-2006 90→60、P-2007 12→24。仮引当が 0 になった品番: P-1001・P-1003・
  P-1005・P-2003・P-2004・P-2008（P-1002 の仮引当は元から 0）。選んだ出力の注文の仮引当だけが片付いた。
- 未登録の品番 P-1007〜P-1012 は、本番の品番マスタが古い 20品番の見本のままのため（見本の在庫表には
  現在の品番が入っている）。現在の `products.csv` は `load_masters.sh` で入れられる。
- 手で SQL を流す代わりに、これでデモの在庫が戻った。

`smoke.sh`（本物の Gemini、ダミー注文 C009 を1枚、入荷 10）: 終了コード 0、33秒。取引先 C009 は本番の
取引先マスタに無く、受付で `needs_review`（取引先を特定できませんでした）→ 再開 → 照合で `needs_review`
（単価が違う・品番を決めきれない）→ 在庫（品番が決まっていない）→ `awaiting_approval` → `confirmed` →
`exported`。段階の記録: 受付 `gemini-3.1-flash-lite` 3.5秒、読取 `gemini-3.5-flash` 8.2秒、照合（埋め込み）
0.7秒、在庫 0.5秒、回答 1.8秒。パスワード設定のリンクの確認（`check_action_link.py`）は OK。
