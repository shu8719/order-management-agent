# 受発注AI 段2（縦に1本通す）実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** アップロードした注文書を、受付係と読取係（Gemini）が読み、照合・在庫・回答は素通りで最終承認待ちまで進め、人が承認・修正・差し戻し・再実行・まとめて承認をして、確定した注文を CSV で出力できるようにする。手元とクラウドの両方で、画面（本物版）からこの通しを動かす。

**Architecture:** 段0〜1の作り（api / worker の2つの FastAPI、正本は Cloud SQL＋RLS、Cloud Tasks・Firestore への送信は outbox 経由、外部はポートの裏）をそのまま広げる。AI の呼び出しは新しいポート `Llm` の裏に置き、段階の処理（handler）はトランザクションの外で結果を作り、書き込みのトランザクションの中で `persist` が DB に反映する。人の操作（承認・差し戻し・再実行）は api の短いトランザクションで注文の状態を変え、同じトランザクションで outbox に次の段階を書く。api は `/api` の下に置き、画面と同じ場所（Firebase Hosting の中継、手元では Vite の中継）から呼ぶ。

**Tech Stack:** 段0〜1と同じ（Python 3.13 / uv / FastAPI / SQLAlchemy 2 / Alembic / pytest + testcontainers / ruff / pyright strict / firebase-admin ・ React 19 + Vite / pnpm 12）。追加: `google-genai`（Vertex AI の Gemini）、`opencv-python-headless`（前処理）。

**Spec:** `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`（以下「設計書」）。特に 7章（処理の流れと状態・確認の基準・壊れないための約束）、8章（データ）、9章（API）、11章（分離と権限）、14章の段2、17章（段0〜1の追記）。画面側の正本は `apps/web/docs/prd.md`・`apps/web/docs/spec/ui-spec.md`・`apps/web/docs/live.md`。

**この計画の範囲:** 設計書14章の段2に、次を足したもの。
- フロントの step-6 から引き取った3件（手元で backend を動かす、画面と同じ場所から API を呼ぶ、`GET /settings` の権限と 401/403 の使い分け）。
- `apps/web/docs/live.md` の「contract にまだ無いもの」のうち段2で使うもの（一覧の件数と版番号、出力していない件数、受信日時・確信度・失敗の理由・回答納期の修正・409 の型、`GET /users`）。
- 段0〜1の台帳から持ち越した項目のうち、段2の作業に重なるもの（Task 1 で一覧にしてリポジトリへ移す）。

照合（pgvector）・在庫の引当・回答の下書き・マスタの編集と在庫の取り込み・候補の在庫数と「おすすめ」の印は段3以降。この計画では素通りのまま。

**ブランチ:** PR #2（`feat/frontend`）を main に入れた後、main から `feat/stage2` を作って進める。

## Global Constraints

- パッケージマネージャ: Python は `uv`、フロントは `pnpm` のみ（`npm` / `npx` は使わない）。
- 検査: backend は `make -C services/backend check`（ruff・pyright strict・pytest）。契約を変えたタスクは、同じタスクの中で `make contract-check` と `cd apps/web && pnpm check && pnpm test` まで通す。生成した型の変更で画面の型検査が落ちたら、そのタスクで最小限の手直し（架空データに足りないフィールドを足す等）をする。画面の振る舞いの変更は Task 10 で行う。
- 会社IDはリクエストのパラメータで受け取らない。トークンのクレームと `users` の行から決める（設計書9章・11章）。
- 新しい業務テーブルはすべて `tenant_id` を持ち、`ENABLE` と `FORCE ROW LEVEL SECURITY`、ポリシーは 0001 と同じ `NULLIF(current_setting('app.tenant_id', true), '')::uuid`、他のテーブルへの外部キーは `tenant_id` を含む複合にする。`juhacchu_app` への権限は SELECT / INSERT / UPDATE（DELETE は `order_lines` だけに与える。Task 1）。
- AI の呼び出し・Cloud Storage・Firestore・Cloud Tasks への送信の間、DB のトランザクションを握らない（設計書7.4）。Cloud Tasks と Firestore への送信は、状態を変えるのと同じトランザクションで outbox に書く。
- 本物の Gemini・Firebase・GCP をテストで呼ばない。`Llm` は記録した応答を返す差し替え（`ScriptedLlm`）でテストする。
- 版番号: 注文の状態か内容が変わるたびに `orders.version` を 1 増やす。人の操作は画面が表示していた版番号を送り、違えば 409 `version_conflict`（設計書7.2 規則6）。
- 確定は必ず人の最終承認で行う（設計書7.3・12章）。
- 段階の試行の上限 `MAX_STAGE_ATTEMPTS = 5` は、人が再開・再計算・再実行するたびに数え直す（Task 8）。
- 画面に出す文（止まった理由・失敗の理由・活動ログ）は日本語。「FAX」は出さない。止まった理由は係の言葉で、1つにつき2文まで（ui-spec 3.3）。
- 秘密（API キー・パスワード・トークン・パスワード設定のリンク）をログ・出力・commit に出さない。
- コミットの最後に、セッションの指示にある Co-Authored-By の行を付ける。

## Review Focus

1. **Gemini が壊れた JSON・空の応答・安全フィルタでの拒否を返す** → その試行は失敗として再試行され、上限で `failed` になり、画面には「読取の処理に5回失敗しました」のような日本語の理由が出る。注文が `processing` のまま残ったり、500 が続いたりしない。→ Task 4 のテスト `test_intake_invalid_llm_output_retries_then_fails`、Task 5 のテスト `test_extraction_unparseable_response_is_a_stage_failure`。
2. **2つのタブで同じ注文を開き、両方で承認を押す** → 先の1回だけが通り、後の1回は 409 `version_conflict` で、outbox のタスクは1つしか増えない。→ Task 8 のテスト `test_double_approve_second_gets_409_and_no_extra_task`。
3. **注文書ではない書類（見積依頼）をアップロードする** → 受付係で `needs_review`（理由付き）になり、読取に進まない。人が承認すれば読取から再開する。→ Task 4 のテスト `test_quote_request_stops_at_intake`、Task 8 のテスト `test_approve_at_intake_resumes_extraction`。
4. **数量が読めない（null）明細がある手書きの注文書** → 読取で `needs_review` になり、人が数量を入れて承認できる。CSV に `None` という文字は出ない。→ Task 5 のテスト `test_missing_quantity_needs_review`、Task 9 のテスト `test_csv_empty_cells_for_missing_values`。
5. **Shift_JIS（cp932）で表せない文字（例: `𠮷`・絵文字）を含む品名を CSV 出力する** → 500 にならず、その文字は `〓` に置き換わって出力される。→ Task 9 のテスト `test_cp932_unencodable_chars_are_replaced`。

---

## ファイル構成（この計画で作る・変えるもの）

```
juhacchu-ai/
├── docker-compose.yml                       （変更なし。手元の PostgreSQL）
├── firebase.json                            Hosting の /api/** → Cloud Run api の中継（Task 11）
├── docs/backend/carry-over.md               段0〜1から持ち越した項目の一覧（Task 1）
├── data/samples/                            見本の注文書と、その作り方（Task 11）
├── services/backend/
│   ├── migrations/versions/0002_stage2.py   新しいテーブル・列・権限（Task 1）
│   ├── scripts/dev.py                       手元で api・worker・見回りを動かす（Task 3）
│   └── src/juhacchu/
│       ├── db/models.py                     新しいテーブルと列（Task 1）
│       ├── auth/dependencies.py             401 と 403 の使い分け（Task 2）
│       ├── api/app.py                       各 API の実装（Task 2・7・8・9）
│       ├── api/root.py                      api を /api の下に置く（Task 3）
│       ├── orders/query.py                  一覧と詳細の読み出し（Task 7）
│       ├── orders/actions.py                承認・差し戻し・再実行・まとめて承認（Task 8）
│       ├── orders/edits.py                  修正内容から、やり直す段階を決める（Task 8）
│       ├── exports/csv.py                   CSV の組み立て（Task 9）
│       ├── tenants/settings.py              会社の設定の読み書き（Task 2）
│       ├── tenants/dev_seed.py              手元用の会社・利用者・取引先・品番（Task 3）
│       ├── llm/port.py                      Llm のポートと結果の型（Task 4）
│       ├── llm/vertex.py                    google-genai での実装（Task 4）
│       ├── llm/canned.py                    手元用の決まった応答（Task 3・4）
│       ├── pipeline/handlers.py             StageResult に persist と usage（Task 4）
│       ├── pipeline/intake.py               受付係（Task 4）
│       ├── pipeline/extraction.py           読取係（Task 5）
│       ├── pipeline/preprocess.py           傾きとかすれの補正（Task 5）
│       ├── pipeline/build.py                本物の handler を組み立てる（Task 4）
│       ├── pipeline/runner.py               persist・使用量の記録・試行の数え直し（Task 4・8）
│       ├── summaries/build.py               要約に取引先・明細数・金額（Task 6）
│       ├── summaries/stats.py               本日の数字（Task 6）
│       ├── adapters/local.py                手元用の BlobStore と TaskQueue（Task 3）
│       └── testing/fakes.py                 ScriptedLlm など（Task 4）
├── apps/web/                                本物版を新しい API に合わせる（Task 10）
└── infra/deploy/                            Vertex AI・signBlob・Hosting（Task 11）
```

---

### Task 1: 持ち越しの一覧と、段2のテーブル

**Files:**
- Create: `docs/backend/carry-over.md`
- Create: `services/backend/migrations/versions/0002_stage2.py`
- Modify: `services/backend/src/juhacchu/db/models.py`
- Modify: `services/backend/tests/test_rls.py`
- Modify: `services/backend/AGENTS.md`（区切りの計画の置き場所の一文）

**Interfaces:**
- Produces（テーブル。列の型は 0001 にそろえる）:
  - `customers`: id, tenant_id, code (text NOT NULL), name, fax, email。UNIQUE(tenant_id, code)
  - `products`: id, tenant_id, code, name, unit, unit_price (int NULL), kind (`stock`/`make_to_order` の CHECK), lead_time_days (int NULL)。UNIQUE(tenant_id, code)。`embedding` 列は段3で足す
  - `order_lines`: id, tenant_id, order_id, line_no, raw_name, raw_code, quantity (int NULL), unit, unit_price (int NULL), product_id (NULL), reply_date (date NULL), confidence (jsonb `{}`), match_candidates (jsonb `[]`)。UNIQUE(order_id, line_no)
  - `reviews`: id, tenant_id, order_id, user_id, action (`approve`/`reject`/`retry` の CHECK), changes (jsonb), comment, created_at
  - `reply_drafts`: id, tenant_id, order_id (UNIQUE), body, updated_at
  - `exports`: id, tenant_id, created_by, created_at, encoding (`shift_jis`/`utf-8-sig`), columns (jsonb。出力した時点の列の並び), order_count, reflected_in_import_id (uuid NULL)
  - `orders` に足す列: customer_id, order_number, requested_date, header_confidence (jsonb `{}`), attempt_floors (jsonb `{}`), confirmed_by, confirmed_at, export_id
  - `stage_runs` に足す列: input (jsonb NULL), model (text NULL), input_tokens (int NULL), output_tokens (int NULL), duration_ms (int NULL)
  - `users` に UNIQUE(tenant_id, email)
  - `outbox` に部分索引 `WHERE sent_at IS NULL`（tenant_id, created_at）
  - `juhacchu_app` に `order_lines` の DELETE（読取のやり直しで明細を置き換えるため・判断）
- Produces（モデル）: `Customer`, `Product`, `OrderLine`, `Review`, `ReplyDraft`, `Export` と、`Order`・`StageRun` の新しい列

- [ ] **Step 1:** `.superpowers/sdd/2026-12-01-stage0-1-foundation/progress.md` の「Carry → stage 2」「minor (deferred)」「Carry to stage 2」の項目を `docs/backend/carry-over.md` に移す。項目ごとに「段2のどの Task で扱うか」か「段3以降・本番前」を書く。本番前の強化（Cloud SQL のバックアップと削除保護、Cloud Build の専用サービスアカウント、worker の ingress を internal に、bucket の権限を狭める、ベースイメージの digest 固定、Firestore の削除保護）は「本番前」にまとめる。
- [ ] **Step 2:** `services/backend/AGENTS.md` の区切りの計画の節に「段2以降の計画は `docs/superpowers/plans/` に置き、`docs/backend/step-N/plan.md` は作らない（判断）」と書く。
- [ ] **Step 3: 失敗するテストを書く**（`tests/test_rls.py`）: 0001 の分離のテストを新しい6つのテーブルに広げる。
  - `test_new_tables_force_rls`: 6つのテーブルすべてで `relrowsecurity` と `relforcerowsecurity` が true。ポリシーの式が 0001 と同じ。
  - `test_other_tenant_rows_invisible_on_new_tables`: 会社 A の行を operator で入れ、会社 B の `tenant_session` からは各テーブルで 0 行。
  - `test_cross_tenant_fk_rejected`: 会社 B の `order_lines` から会社 A の注文を指す INSERT が外部キー違反になる。
  - `test_app_can_delete_order_lines_only`: `juhacchu_app` で `order_lines` は DELETE でき、`orders` の DELETE は権限エラー。
  - `test_users_email_unique_per_tenant`: 同じ会社で同じ email の2行目は一意制約違反、別の会社なら入る。
- [ ] **Step 4:** テストを走らせて失敗を確かめる: `cd services/backend && uv run pytest tests/test_rls.py -q` → 新しいテーブルが無くて FAIL。
- [ ] **Step 5:** `0002_stage2.py` と `models.py` を書く（0001 と同じく、制約・RLS・権限はマイグレーションにだけ書く）。
- [ ] **Step 6:** `make -C services/backend check` が通る。
- [ ] **Step 7: Commit** `feat(backend): add stage-2 tables, columns and grants with tenant isolation`

---

### Task 2: 401 と 403 の使い分け、設定・利用者・取引先・品番を読む API

**Files:**
- Modify: `services/backend/src/juhacchu/auth/dependencies.py`
- Create: `services/backend/src/juhacchu/tenants/settings.py`
- Modify: `services/backend/src/juhacchu/api/app.py`、`contract/api_schemas.py`
- Modify: `services/backend/src/juhacchu/adapters/firebase_identity.py`（API キーをヘッダーで送る）
- Test: `tests/test_auth.py`、`tests/test_settings_api.py`、`tests/test_reference_api.py`、`tests/test_firebase_identity.py`

**Interfaces:**
- Produces: `load_settings(session: Session, tenant_id: UUID) -> TenantSettings`（空の `tenants.settings` は既定値）、`save_settings(session, tenant_id, settings: TenantSettings) -> TenantSettings`
- Produces: `DEFAULT_CSV_COLUMNS: list[str]` = 設計書9章の14列（受注番号, 取引先コード, 取引先名, 注文番号, 受注日, 希望納期, 回答納期, 行番号, 品番, 品名, 数量, 単位, 単価, 金額）
- Produces（契約）: `ConflictResponse { code: Literal["version_conflict", "invalid_state", "nothing_to_export"], current_version: int | None }`、`ErrorOut` を 502 に使う。`CustomerOut` に `code: str`。
- Produces（API）: `GET /settings`（viewer）、`PUT /settings`（admin）、`GET /users`（viewer。`list[UserOut]`、役割の順 admin→approver→viewer、次に email）、`GET /customers`・`GET /products`（viewer。code の順）。`PUT /customers`・`PUT /products` は 501 のまま（段3）。

- [ ] **Step 1: 失敗するテストを書く**
  - `test_auth.py`: トークンなし・壊れたトークン → 401。クレームの欠け・`users` の行なし・停止中・クレームと行の会社か役割の食い違い → **401**（今は 403。利用者として認められないので 401 にする。画面はトークンを取り直して1回だけ再試行し、だめならログイン画面へ戻す）。役割が足りない（viewer が `POST /documents`）→ **403**。段0〜1の `test_claims_without_user_row_is_forbidden` などは期待値を 401 に直し、名前も `..._is_unauthorized` に変える。
  - `test_settings_api.py`: `test_viewer_can_read_settings`（200、空の設定なら `csv_columns == DEFAULT_CSV_COLUMNS`、`csv_encoding == "shift_jis"`、`review_criteria.extraction_confidence_min == 0.85`）、`test_approver_cannot_put_settings`（403）、`test_admin_put_settings_roundtrip`、`test_put_settings_rejects_unknown_or_duplicate_columns`（422）、`test_put_settings_rejects_out_of_range_criteria`（確信度・類似度が 0〜1 の外、`quantity_ratio_max < 1` → 422）、`test_settings_isolated_per_tenant`。
  - `test_reference_api.py`: `test_viewer_lists_users_sorted`、`test_users_of_other_tenant_not_listed`、`test_viewer_lists_customers_and_products`、`test_put_products_still_501`。
  - `test_firebase_identity.py`: `test_send_oob_code_sends_key_in_header`（URL のクエリに `key=` が無く、`X-Goog-Api-Key` ヘッダーに入る）。
- [ ] **Step 2:** 走らせて失敗を確かめる: `uv run pytest tests/test_auth.py tests/test_settings_api.py tests/test_reference_api.py tests/test_firebase_identity.py -q`
- [ ] **Step 3:** 実装する。`users/invite` と `users/{uid}/deactivate` の OpenAPI に 409（`ErrorOut`）と 502（`ErrorOut`）を書く。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5:** 設計書9章の表の `GET/PUT /settings` の権限を「閲覧は viewer、変更は admin」に、`GET /users`（viewer）の行を足す。11章の末尾に「利用者として認められない（クレームの欠け・行なし・停止中・食い違い）は 401、役割が足りないときは 403」と足す。
- [ ] **Step 6: Commit** `feat(backend): split 401/403, open settings/users/customers/products for reading`

---

### Task 3: 手元で backend を通しで動かす、api を /api の下に置く

**Files:**
- Create: `services/backend/src/juhacchu/api/root.py`
- Create: `services/backend/src/juhacchu/adapters/local.py`
- Create: `services/backend/src/juhacchu/llm/canned.py`（Task 4 のポートの型を先にここで使うので、`llm/port.py` も最小限ここで作る）
- Create: `services/backend/src/juhacchu/tenants/dev_seed.py`
- Create: `services/backend/scripts/dev.py`
- Modify: `services/backend/src/juhacchu/main.py`、`settings.py`、`infra/deploy/smoke.sh`（`/api/health` と `/api/documents`）
- Modify: `services/backend/.gitignore`（`.local/`）、`services/backend/AGENTS.md`（手元での動かし方）
- Test: `tests/test_local_adapters.py`、`tests/test_root.py`、`tests/test_dev_seed.py`

**Interfaces:**
- Produces: `create_root(api: FastAPI) -> FastAPI` … `/api` に api を mount した app。`main.api_app()` はこれを返す。`contract/openapi.json` は今までどおり接頭辞なしのパスで出す（画面は `baseUrl` に `/api` を付ける）。
- Produces: `Settings.llm: Literal["vertex", "canned"] = "vertex"`、`Settings.local_dir: str = ".local"`、`Settings.firebase_emulators: bool`（`FIREBASE_AUTH_EMULATOR_HOST` が設定されていれば true）
- Produces: `LocalBlobStore(root: Path, signing_key: bytes, base_url: str)` … `put` はファイルに書き、`signed_url` は `{base_url}/local-blobs/{path}?exp={unix}&sig={hmac_sha256}` を返す。`environment == "local"` のときだけ、root app が `GET /api/local-blobs/{path:path}` を出す（署名と期限を確かめ、`..` を含むパスは 404）。
- Produces: `HttpTaskQueue(worker_url: str, max_attempts: int)` … `enqueue` は同じ `task_name` を二度目以降は無視し、別のスレッドで `POST {worker_url}{url_path}` を送る。503 か接続の失敗なら 2・4・8・16 秒あけて、`X-CloudTasks-TaskRetryCount` を増やしながら `max_attempts` 回まで送る（Cloud Tasks の真似）。
- Produces: `CannedLlm` … 受付は「注文書、取引先 = 手元の種の1社目」、読取は「2行の明細（確信度 0.95）」を返す決まった応答。`JUHACCHU_LLM=canned` で使う。
- Produces: `seed_dev(operator_engine, identity_admin, summaries) -> None` … 冪等。会社「大阪精機（開発用）」、取引先3社、品番5件、利用者 `sato@example.com`（approver）・`suzuki@example.com`（admin）・`takahashi@example.com`（viewer）を、DB・Auth エミュレータ（パスワード `password123`、クレーム `tenantId`・`role`）・Firestore の `members` に作る。利用者のメールアドレスとパスワードは画面の `pnpm emulators:seed` と同じにする。
- Produces: `uv run python scripts/dev.py` … 次を前提に、api（:8000）・worker（:8001）・1分ごとの見回り（`POST /internal/sweep`）を起動する: `docker compose up -d postgres`、Auth・Firestore エミュレータ（`--project demo-juhacchu`）、マイグレーション。起動前に足りないもの（DB に繋がらない、エミュレータが無い）を名前を挙げて知らせて止まる。初回は `scripts/dev.py seed` で種をまく。

- [ ] **Step 1: 失敗するテストを書く**
  - `test_local_adapters.py`: `test_local_blob_roundtrip_and_signature`（正しい署名で読める、署名違い・期限切れ・`..` は 404）、`test_http_task_queue_dedupes_by_name`、`test_http_task_queue_retries_503_with_increasing_retry_count`（偽の worker が2回 503、3回目 200 → 3回届き、ヘッダーは 0,1,2）。
  - `test_root.py`: `test_api_served_under_prefix`（`/api/health` が 200、`/health` は 404）、`test_local_blobs_route_only_in_local`（`environment="production"` では 404）。
  - `test_dev_seed.py`: `test_seed_dev_is_idempotent`（2回呼んでも会社1つ・利用者3人・取引先3社。偽の IdentityAdmin と記録する SummaryStore を使う）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。`main.py` は `environment == "local"` のとき、GCS・Cloud Tasks の代わりに `LocalBlobStore`・`HttpTaskQueue` を組み、Firestore と Firebase Auth は環境変数 `FIRESTORE_EMULATOR_HOST`・`FIREBASE_AUTH_EMULATOR_HOST` でエミュレータに繋ぐ（firebase-admin と google-cloud-firestore の標準の仕組み）。エミュレータに対しては、パスワード設定のメールを送らずにログに「(emulator) password-setup mail skipped for <uid>」とだけ出す（メールアドレスは出さない）。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: 手で確かめる:** `services/backend/AGENTS.md` に書いた手順で起動し、`curl` で `sato@example.com` の ID トークンを Auth エミュレータから取り、`POST http://127.0.0.1:8000/api/documents` に見本の PDF（`services/backend/tests/fixtures/order.pdf`）を送る。`JUHACCHU_LLM=canned` で、注文が `awaiting_approval` まで進み、Firestore エミュレータの `orderSummaries` に書かれることを確かめる（この時点では handler は素通りでもよい）。
- [ ] **Step 6:** `infra/deploy/smoke.sh` のパスを `/api/...` に直す（デプロイは Task 11）。
- [ ] **Step 7: Commit** `feat(backend): run api, worker and sweeper locally; serve the api under /api`

---

### Task 4: Llm の差し替え口、handler の書き込みと記録、受付係

**Files:**
- Create/Modify: `src/juhacchu/llm/port.py`、`llm/vertex.py`、`llm/canned.py`
- Modify: `src/juhacchu/pipeline/handlers.py`、`pipeline/runner.py`、`worker/app.py`、`main.py`、`settings.py`
- Create: `src/juhacchu/pipeline/intake.py`、`pipeline/build.py`
- Modify: `src/juhacchu/ports.py`（`BlobStore.get`）、`adapters/gcs.py`、`testing/fakes.py`
- Test: `tests/test_intake.py`、`tests/test_runner.py`、`tests/llm_responses/intake_*.json`

**Interfaces:**
- Produces:
  ```python
  class Llm(Protocol):
      def generate(self, *, model: str, prompt: str, images: Sequence[bytes], schema: type[T]) -> LlmResult[T]: ...
  @dataclass(frozen=True)
  class LlmResult(Generic[T]):
      value: T; model: str; input_tokens: int; output_tokens: int
  class LlmOutputError(Exception): ...   # JSON として読めない・型に合わない・空・安全フィルタでの拒否
  ```
- Produces: `VertexLlm(project: str, location: str)` … `google.genai.Client(vertexai=True, ...)`、`response_mime_type="application/json"` と `response_schema` に Pydantic の型を渡し、`schema.model_validate_json` で読む。読めなければ `LlmOutputError`。
- Produces: `Settings.intake_model = "gemini-3.1-flash-lite"`、`Settings.extraction_model = "gemini-3.5-flash"`、`Settings.llm_location = "global"`（正しい値は Task 11 で本物を呼んで確かめる）
- Produces: `BlobStore.get(path: str) -> bytes`（GCS・ローカル・メモリの3つに足す）
- Produces: `StageResult` に `persist: Callable[[Session, Order], None] | None = None`、`usage: StageUsage | None = None`（`model`, `input_tokens`, `output_tokens`）、`input: dict[str, object] | None = None` を足す。`commit_result` は持ち主であることを確かめた後、状態を変える前に `persist(session, order)` を呼び、`stage_runs` に `input`・`model`・トークン数・`duration_ms`（受け取りから書き込みまで。`Clock` で測る）を書く。
- Produces: `build_handlers(deps: WorkerDeps, llm: Llm) -> Mapping[Stage, StageHandler]` … intake と extraction は本物、ほかは素通り。`WorkerDeps` に `llm: Llm | None` を足し、`main.build_worker_deps` が `Settings.llm` に応じて `VertexLlm` か `CannedLlm` を組む。テストの既定は今までどおり素通り。
- Produces: `IntakeOutput(BaseModel)`: `doc_type: Literal["order", "quote_request", "change", "cancel", "other"]`、`customer_code: str | None`、`multiple_orders: bool`。
- Produces: `intake_handler(deps, llm) -> StageHandler` … 1ページ目の画像と、その会社の取引先の一覧（code と name）をプロンプトに入れて `intake_model` を呼ぶ。`customer_code` が一覧に無ければ null として扱う。`persist` は `orders.customer_id` を書く。止まる理由（`review_reasons`、それぞれ係の言葉で）:
  - 種類が注文以外: `この書類は{見積依頼|変更の連絡|取消の連絡|注文書以外}のようです。注文として進めてよいか確かめてください。`
  - 取引先が分からない: `取引先を特定できませんでした。取引先を選んでください。`
  - 複数の注文: `1つの書類に複数の注文が入っているようです。分けずに進めてよいか確かめてください。`

- [ ] **Step 1: 失敗するテストを書く**（`ScriptedLlm` は `(model, schema)` ごとに、記録した JSON か例外を順に返す差し替え。`testing/fakes.py` に置く）
  - `test_intake_order_with_known_customer_advances`（`customer_id` が入り、`extraction` が `queued`、`stage_runs` に model・トークン数・`duration_ms`）
  - `test_quote_request_stops_at_intake`（`needs_review`、理由が上の文、outbox に extraction のタスクが無い）
  - `test_unknown_customer_code_is_treated_as_unknown`（LLM が一覧に無い code を返す → 取引先が分からない理由）
  - `test_intake_invalid_llm_output_retries_then_fails`（`LlmOutputError` を5回 → 最後の配信で `failed`、`stage_runs.error` に例外名）
  - `test_intake_is_idempotent`（同じ注文の intake を2回配信しても、`customer_id` と outbox のタスクは1つ）
  - `test_runner.py` に `test_persist_runs_only_when_still_owner`（期限切れで別の試行が引き継いだ後の書き込みでは `persist` が呼ばれない）
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。プロンプトは `pipeline/intake.py` の定数に置き、版（`PROMPT_VERSION`）を `stage_runs.input` に残す。画像は長い辺を 2000px 以下に縮めて送る。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): llm port, stage persistence and usage records, intake clerk`

---

### Task 5: 読取係（前処理と抽出）

**Files:**
- Create: `src/juhacchu/pipeline/preprocess.py`、`pipeline/extraction.py`
- Modify: `src/juhacchu/pipeline/build.py`、`documents/validate.py`（アルファを白で合成）、`pyproject.toml`（`opencv-python-headless`）
- Test: `tests/test_preprocess.py`、`tests/test_extraction.py`、`tests/llm_responses/extraction_*.json`、`tests/test_upload.py`

**Interfaces:**
- Produces: `preprocess_page(png: bytes) -> bytes` … グレースケール化、傾きの補正（文字の画素の `minAreaRect` の角度が 0.5°〜15° のときだけ回す）、CLAHE でかすれを補う、長い辺を 3000px 以下に縮める。PNG を返す。
- Produces: `ExtractionOutput(BaseModel)`:
  - `order_number: Field[str]`、`requested_date: Field[date]`（`Field[T]` は `{value: T | None, confidence: float}`）
  - `lines: list[ExtractedLine]`、`ExtractedLine`: `line_no: int`、`raw_name: Field[str]`、`raw_code: Field[str]`、`quantity: Field[int]`、`unit: Field[str]`、`unit_price: Field[int]`
- Produces: `extraction_handler(deps, llm) -> StageHandler` … 全ページを前処理して `extraction_model` に渡す。プロンプトには受信日（日本時間）を入れ、年の無い日付はそれを基準に補うよう指示する。`persist` は `order_lines` をこの注文の分だけ消して入れ直し（冪等）、`orders.order_number`・`requested_date`・`header_confidence` を書く。確信度は `order_lines.confidence` に `{"raw_name": 0.9, ...}` の形で持つ。
- 止まる理由（基準は会社の設定 `review_criteria.extraction_confidence_min`、初期値 0.85）:
  - 確信度が基準未満の項目: `{N}行目の{品名|品番|数量|単位|単価}が読み取りにくいため、確かめてください。`（明細ごと・項目ごとに1つ。見出しの項目は `注文番号|希望納期が読み取りにくいため、確かめてください。`）
  - 数量が読めない（null）: `{N}行目の数量が読み取れませんでした。数量を入れてください。`
  - 明細が0行: `明細を読み取れませんでした。原本を確かめてください。`
- `progress_text` は段0〜1のまま（`{n}枚を読取中`）。

- [ ] **Step 1: 失敗するテストを書く**
  - `test_preprocess.py`: `test_deskews_rotated_text`（5°回した合成画像 → 補正後の角度が 0.5°未満）、`test_leaves_straight_page_untouched_angle`、`test_downscales_long_side`。
  - `test_extraction.py`: `test_clean_order_advances_to_matching`（明細2行が入り、`matching` が `queued`）、`test_low_confidence_needs_review`（理由の文が上のとおり）、`test_missing_quantity_needs_review`、`test_threshold_comes_from_tenant_settings`（基準 0.5 にすれば 0.6 の項目で止まらない）、`test_extraction_is_idempotent_replaces_lines`（2回配信で明細は2行のまま）、`test_extraction_unparseable_response_is_a_stage_failure`。
  - `test_upload.py` に `test_transparent_png_composited_on_white`（透明の部分が白になる）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): extraction clerk with deskew and contrast preprocessing`

---

### Task 6: 表示用の要約と本日の数字

**Files:**
- Modify: `src/juhacchu/summaries/build.py` と、その呼び出し元（`documents/ingest.py`、`pipeline/runner.py`、`pipeline/sweeper.py`）
- Create: `src/juhacchu/summaries/stats.py`
- Modify: `src/juhacchu/pipeline/sweeper.py`
- Test: `tests/test_summaries.py`、`tests/test_stats.py`

**Interfaces:**
- Produces: `build_order_summary(session: Session, order: Order, now: datetime) -> OrderSummaryDoc` … 原本・取引先・明細をこの session で読み、`customerName`（取引先の名前。未定なら null）、`lineCount`、`amount`（数量と単価の両方がある明細の 数量×単価 の和。1行も無ければ null）を入れる。
- Produces: `build_stats(session: Session, today: date) -> StatsDoc`（日付は日本時間）… `received`（今日受け取った原本の数）、`receivedUpload`・`receivedEmail`、`noEditApprovalRate`（今日確定した注文のうち `human_edited` でないものの割合。0件なら null）、`avgSeconds`（今日受け取った注文で回答の段階を終えたものの、受信から回答の段階の最初の `committed` の `finished_at` までの秒数の平均。0件なら null）。
- 見回りは、会社ごとに1分に1回 `put_stats` を直接呼ぶ（毎回すべてを数え直すので outbox は使わない・判断）。失敗してもほかの見回りを止めない。

- [ ] **Step 1: 失敗するテストを書く**: `test_summary_has_customer_lines_and_amount`、`test_summary_amount_null_without_prices`、`test_stats_counts_today_in_jst`（日本時間の0時をまたぐ受信）、`test_stats_rates_null_when_nothing_confirmed`、`test_sweep_writes_stats_per_tenant`、`test_stats_failure_does_not_block_sweep`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): fill order summaries from lines and write today's stats from the sweeper`

---

### Task 7: 注文一覧と注文の詳細

**Files:**
- Create: `src/juhacchu/orders/query.py`
- Modify: `src/juhacchu/api/app.py`、`contract/api_schemas.py`
- Test: `tests/test_orders_read.py`

**Interfaces:**
- Produces（契約の変更）:
  - `OrderSummaryOut` に `version: int`
  - `OrderListResponse` に `page_size: int`、`counts: OrderCounts`（`all`, `processing`, `review`, `confirmed`, `rejected`, `failed`。タブと status の対応は `apps/web/src/app/shared/domain/order-tabs.ts` と同じ: processing = queued+processing、review = needs_review+awaiting_approval）
  - `OrderDetail` に `received_at: datetime`、`source: Source`、`header_confidence: dict[str, float]`、`failure_reason: str | None`
- Produces: `GET /orders`（viewer）… `status` はカンマ区切りの status の並び（知らない値は 422）、`date_from`・`date_to` は日本時間の日付で受信日に対して両端を含む、`q` は数字だけなら受注番号の一致、それ以外は取引先名か注文番号の部分一致。1ページ 20 件、受信の新しい順（同じなら受注番号の大きい順）。`total` は今の絞り込みの件数、`counts` は status 以外の絞り込み（期間・検索語）を当てた件数。
- Produces: `GET /orders/{id}`（viewer）… 明細（行番号の順）、取引先、ページ画像の期限付き URL（15分）、`stage_history`（`stage_runs` の `discarded` を除き、`committed` → `succeeded`、`failed` → `failed`、結果なし → `processing`）、`reply_draft`、`failure_reason`（`failed` のときだけ。`{作業の名前}の処理に{試行の数}回失敗しました。再実行できます。`。例外の文はそのまま出さない）。他社の注文・無い注文は 404。

- [ ] **Step 1: 失敗するテストを書く**: `test_list_filters_by_comma_statuses`、`test_list_counts_ignore_status_filter`、`test_list_date_range_is_jst_inclusive`、`test_list_q_matches_receipt_no_customer_or_order_number`、`test_list_paginates_20_newest_first`、`test_list_rejects_unknown_status`、`test_detail_has_lines_pages_history_and_version`、`test_detail_failure_reason_is_japanese_not_exception_text`、`test_other_tenant_order_is_404`（一覧にも出ない）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): order list with tab counts and order detail`

---

### Task 8: 承認・差し戻し・再実行・まとめて承認

**Files:**
- Create: `src/juhacchu/orders/edits.py`、`orders/actions.py`
- Modify: `src/juhacchu/pipeline/runner.py`（試行の上限を数え直す）、`api/app.py`、`contract/api_schemas.py`
- Test: `tests/test_order_edits.py`、`tests/test_order_actions.py`、`tests/test_runner.py`

**Interfaces:**
- Produces（契約の変更）: `LineEdit` に `reply_date: date | None = None`。409 は `ConflictResponse`。
- Produces: `restart_stage(order: Order, lines: Sequence[OrderLine], edits: ApproveRequest) -> Stage | None` … 修正からやり直す段階を決める（設計書7.2 規則5。画面の `order-edit.ts` の「計算に関わる修正」と同じ判定）:
  - 取引先を変えた → `matching`
  - 数量・単位・希望納期を変えた、または、すでに決まっていた品番を別の品番に変えた → `allocation`
  - 品番が決まっていなかった行で品番を選んだ、品名・注文番号・回答納期だけを変えた → やり直さない（`None`）
  - 複数に当たれば、いちばん前の段階
- Produces: `approve(session, principal, order_id, request: ApproveRequest, now) -> ApproveResponse`:
  - `version` が違う → 409 `version_conflict`。status が `needs_review`・`awaiting_approval` 以外 → 409 `invalid_state`。存在しない `line_no` → 422。
  - 修正を明細と注文に書き、修正があれば `human_edited = true`、`reviews` に `approve` と `changes`。
  - `needs_review` のとき: 再開する段階 = `NEXT_STAGE[今の段階]` と `restart_stage(...)` のうち前のほう。`review_reasons` を空にし（`ever_flagged` は残す）、その段階を `queued` にして outbox にタスク・要約・活動を書く。`outcome = "resumed"`。
  - `awaiting_approval` のとき: `restart_stage` が `None` なら `confirmed`（`confirmed_by`・`confirmed_at`）、`outcome = "confirmed"`。段階があれば、その段階を `queued` にして `outcome = "recomputing"`（やり直しの後、また `awaiting_approval` に戻る。段3で古い仮引当を戻す処理をここに足す）。
  - 再開・やり直しのとき、その段階から `reply` までの各段階の `attempt_floors[段階]` を、その時点の `next_attempt(...) - 1` にする。
- Produces: `reject(session, principal, order_id, request: RejectRequest, now) -> OrderDetail` … `needs_review`・`awaiting_approval`・`failed` のときだけ。`rejected` にし、`reviews` に理由を残す。理由が空白だけなら 422。
- Produces: `retry(session, principal, order_id, now) -> OrderDetail` … `failed` のときだけ。その段階を `queued` にし、試行の数え直しをして outbox にタスクを書く。`reviews` に `retry`。
- Produces: `approve_batch(session, principal, request: BatchApproveRequest, now) -> BatchApproveResponse` … 1件ずつ: 見えない → `not_found`、版番号が違う → `version_conflict`、`awaiting_approval` かつ `ever_flagged` でも `human_edited` でもない、を満たさない → `not_batch_approvable`。満たすものだけ `confirmed`。
- Produces（runner）: `claim` の上限の判定を `attempt - attempt_floors.get(stage, 0) > MAX_STAGE_ATTEMPTS` にする。見回りの登録し直しも同じ判定を使う。
- どの操作も `version` を1増やし、同じトランザクションで要約と活動を outbox に書く（活動の文: `#{受注番号} を{利用者の表示名}さんが承認しました` / `差し戻しました` / `再実行しました`。課長の机の `agentId` は `manager`）。

- [ ] **Step 1: 失敗するテストを書く**
  - `test_order_edits.py`: 上の表を1行ずつ確かめる表形式のテスト（取引先 → matching、数量 → allocation、品番を null から選ぶ → None、品番を別の品番へ → allocation、品名だけ → None、回答納期だけ → None、取引先と数量 → matching）。
  - `test_order_actions.py`:
    - `test_approve_at_intake_resumes_extraction`
    - `test_approve_needs_review_clears_reasons_keeps_ever_flagged`
    - `test_approve_awaiting_without_edits_confirms`
    - `test_approve_awaiting_with_name_only_edit_confirms_and_marks_edited`
    - `test_approve_awaiting_with_quantity_edit_recomputes_from_allocation`（その後の配信で再び `awaiting_approval`）
    - `test_double_approve_second_gets_409_and_no_extra_task`
    - `test_approve_processing_order_is_409_invalid_state`
    - `test_reject_requires_reason_and_ends_order`
    - `test_retry_failed_order_runs_again_after_attempt_cap`（上限で `failed` → 再実行 → 新しい試行が受け取られる）
    - `test_resume_after_four_runs_is_not_failed_by_cap`
    - `test_batch_approve_skips_flagged_edited_and_stale`
    - `test_viewer_cannot_approve`（403）、`test_other_tenant_cannot_approve`（404）
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): approve, resume, recompute, reject, retry and batch approval`

---

### Task 9: CSV 出力

**Files:**
- Create: `src/juhacchu/exports/csv.py`
- Modify: `src/juhacchu/api/app.py`、`contract/api_schemas.py`
- Test: `tests/test_exports.py`

**Interfaces:**
- Produces（契約の変更）: `GET /exports` の応答を `ExportStatusOut { pending_count: int, items: list[ExportOut] }`（新しい順に50件まで）にする。
- Produces: `POST /exports`（approver）… `confirmed` で `export_id` が空の注文を `FOR UPDATE` で取り、1つの出力にまとめ、`exports` に会社の設定の列の並びと文字コードを写して保存する。対象が無ければ 409 `nothing_to_export`。
- Produces: `render_csv(session: Session, export: Export) -> bytes` … CSV は保存せず、ダウンロードのたびに DB から作る（確定した注文は変わらず、列と文字コードは出力の行に写してあるので、何度でも同じ内容になる・判断。Cloud Storage への書き込みをトランザクションの中でしないため）。1明細1行、明細の無い注文は明細の欄を空にした1行。列の中身: 受注番号=receipt_no、取引先コード・取引先名=取引先、注文番号、受注日=受信日（日本時間）、希望納期、回答納期=明細の reply_date、行番号、品番=決まった品番の code（無ければ読み取った品番）、品名=決まった品番の名前（無ければ読み取った品名）、数量、単位、単価=明細の単価（無ければ品番マスタの単価）、金額=数量×単価（どちらか無ければ空）。日付は `YYYY-MM-DD`。値が無い欄は空。改行は CRLF。`shift_jis` は cp932 で書き、表せない文字は `〓` にする。`utf-8-sig` は BOM 付き。
- Produces: `GET /exports/{id}.csv`（approver）… `Content-Type: text/csv; charset=Shift_JIS`（または `UTF-8`）、`Content-Disposition: attachment; filename="juchu-{YYYYMMDD-HHMM}.csv"`。他社の出力は 404。

- [ ] **Step 1: 失敗するテストを書く**: `test_export_takes_confirmed_unexported_once`（2回目は 409 `nothing_to_export`）、`test_concurrent_exports_do_not_share_orders`、`test_csv_columns_follow_settings_snapshot`（出力の後で設定を変えても、同じ出力のダウンロードは同じバイト列）、`test_csv_empty_cells_for_missing_values`、`test_cp932_unencodable_chars_are_replaced`、`test_utf8_sig_has_bom`、`test_pending_count_in_export_status`、`test_other_tenant_export_is_404`、`test_viewer_cannot_export`（403）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): CSV export batches rendered on demand in Shift_JIS or UTF-8`

---

### Task 10: 画面の本物版を新しい API に合わせる

`apps/web/AGENTS.md` の決まり（TDD、検査、ステップの終わりの報告）に従う。

**Files:**
- Modify: `apps/web/src/app/shared/live/authorized-fetch.ts`、`shared/data/live-data-source.ts`、`shared/data/select-data-source.ts`、`vite.config.ts`、`package.json`（`dev:local`）、`docs/live.md`
- Test: 各ファイルの `*.test.ts`、E2E は架空データ版のまま

**Interfaces:**
- Consumes: Task 2・3・7・8・9 の API（`/api` の下）と生成型。
- Produces:
  - `authorized-fetch.ts`: 401 だけ、トークンを取り直して1回再試行し、だめならログイン画面へ。403 は `ForbiddenError` にして呼び出し元へ返す（ログアウトしない）。画面は `この操作の権限がありません` を出す（ui-spec の文言の表に足す）。
  - `live-data-source.ts`: 注文一覧は1回の問い合わせにし、`counts`・`page_size`・`version` を応答から使う。出力の状態は `GET /exports` の `pending_count` を使う。確認画面の受信日時・確信度・失敗の理由を `OrderDetail` から読む。承認の修正に `reply_date` を送る。409 の `ConflictResponse.code` が `version_conflict` のときだけ `VersionConflictError`。設定の利用者の一覧は `GET /users`。
  - `VITE_API_BASE_URL` の既定を `/api` にし、`vite.config.ts` に `/api` → `http://127.0.0.1:8000` の中継を足す。`pnpm dev:local` は、エミュレータと手元の backend（Task 3）に繋ぐ本物版。
  - `docs/live.md` を書き直す（手元で通しを動かす手順、契約に入ったもの、まだ無いもの）。

- [ ] **Step 1: 失敗するテストを書く**: `authorized-fetch.test.ts` に `403 はログアウトせず ForbiddenError`、`401 は1回だけ再試行`。`live-data-source.test.ts` に `一覧は1回だけ問い合わせ counts を使う`、`版番号は応答から読む`、`409 invalid_state は VersionConflictError にしない`、`承認で reply_date を送る`。
- [ ] **Step 2:** `pnpm test` で失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: 手で確かめる:** Task 3 の手順で backend とエミュレータを起動し、`pnpm dev:local` の画面で `sato@example.com` でログインし、見本の注文書をアップロード → AIオフィスで紙が机を進む → 確認待ち → 承認 → CSV 出力までを、`JUHACCHU_LLM=canned` で通す。`takahashi@example.com`（viewer）で設定を開いて値が見え、ログイン画面へ戻されないことも確かめる。画面の写しを `apps/web/docs/live/` に残す。
- [ ] **Step 6: Commit** `feat(web): use the stage-2 API (counts, versions, 401/403, exports) through /api`

---

### Task 11: Google Cloud に置き、本物の Gemini で通しを確かめる

**Files:**
- Modify: `firebase.json`、`infra/deploy/setup.sh`、`deploy.sh`、`smoke.sh`、`README.md`
- Create: `data/samples/make_sample_order.py`、`data/samples/order-sample-01.pdf`、`data/samples/README.md`
- Modify: 設計書17章（追記）

**Interfaces:**
- Produces: `firebase.json` の hosting の `rewrites` の先頭に `{"source": "/api/**", "run": {"serviceId": "api", "region": "asia-northeast1"}}`。
- Produces: `setup.sh` で、Vertex AI API（`aiplatform.googleapis.com`）を有効にし、worker のサービスアカウントに `roles/aiplatform.user`、api のサービスアカウントに自分自身への `roles/iam.serviceAccountTokenCreator`（期限付き URL の signBlob）を与える。
- Produces: `make_sample_order.py --font <ttf/ttc のパス> --out <pdf>` … 架空の取引先・3行の明細の A4 の注文書を作る。作った PDF を commit する（フォントは commit しない）。実在の会社名・人名は使わない。

- [ ] **Step 1:** 見本の注文書を作る（macOS では `--font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"`）。
- [ ] **Step 2: モデル ID を確かめる:** 手元の ADC で、`Settings.intake_model`・`extraction_model`・`llm_location` の値のまま `VertexLlm` を1回ずつ呼ぶ小さなスクリプトを `infra/deploy/check_models.py` に置いて実行する。404 なら、`gemini-3.1-flash-lite` の代わりに `gemini-3.5-flash-lite` を試し、通った値を `Settings` の既定と設計書17章に書く。`llm_location = "global"` で通らなければ `asia-northeast1` を試す。
- [ ] **Step 3:** `setup.sh`（足した部分だけ）、マイグレーション（`juhacchu_migrator` でログインして実行）、`deploy.sh` で api・worker を出し直し、`pnpm build` した画面を Hosting に出す（`VITE_API_BASE_URL=/api`）。
- [ ] **Step 4: 通しを確かめる**（`smoke.sh` に足す）: Hosting の URL の `/api/documents` へ見本の注文書をアップロード → 本物の Gemini で `awaiting_approval`（明細が3行）か、理由付きの `needs_review` になる → 承認 → `POST /exports` → CSV に3行。かかった秒数と、`stage_runs` のトークン数を報告に書く。
- [ ] **Step 5: 大きなファイルを確かめる:** 19MB 前後の PDF を Hosting 経由でアップロードし、201 か 400（`too_large` 以外の理由なら原因を調べる）になることを確かめる。Hosting の中継が大きさか時間で断るなら、api に CORS（許可する origin は Hosting のドメインだけ。設定 `JUHACCHU_ALLOWED_ORIGINS`）を足し、画面の `VITE_API_BASE_URL` を Cloud Run の URL にする形に切り替え、そのことを設計書17章に書く。
- [ ] **Step 6: 停止の確認（持ち越し）:** 本物の Firestore で、開いている購読が利用者の停止の後に新しい注文を受け取らないことを、画面で1回確かめて報告に書く。
- [ ] **Step 7:** 設計書17章に「段2の実装で決めたこと」を足す: api を `/api` の下に置き Hosting で中継したこと、401/403 の使い分け、`GET /settings` と `GET /users` を viewer に開いたこと、やり直しの表（品番の未決からの選択と回答納期は計算に関わらない）、試行の数え直し（`attempt_floors`）、CSV をダウンロードのたびに作ること、cp932 と `〓`、モデル ID、Google ADK をまだ使わず `google-genai` を直接使ったこと（段2の受付・読取は1回の構造化出力の呼び出しで足りるため。照合で道具を使う段3で見直す）。
- [ ] **Step 8: Commit** `chore(infra): deploy stage 2 with Vertex AI and the Hosting /api rewrite`
