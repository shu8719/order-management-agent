# AGENTS.md

受発注AIのバックエンド。1つの Python パッケージ `juhacchu`（`src/juhacchu/`）から、FastAPI の `api`（画面向けのAPI）と `worker`（Cloud Tasks から呼ばれるパイプラインの各段階）の2つのアプリを作る（`create_api` / `create_worker`）。正本は Cloud SQL（PostgreSQL）で、Firestore は表示用の写し。外部サービス（Cloud Storage・Cloud Tasks・Firestore・Firebase Auth）はすべて `juhacchu.ports` の Protocol の裏に置く。`contract/` はこのサービスが出力するもので、手で編集しない。(`CLAUDE.md` はこのファイルへの symlink)

パッケージマネージャは `uv` のみを使う（`pip` は使わない）。Python は 3.13。

## TDD

実装はテスト駆動で進める。

1. 実装の前に、作るものの受け入れ条件から、テストリストを作る。受け入れ条件の 1 件ごとに、それを確かめるテストを 1 件以上対応させる。
2. テストリストから 1 件を選び、テストを書いて、失敗することを確かめる。
3. そのテストを通す実装を書き、テストが通ることを確かめる。
4. テストが通る状態を保ったまま、リファクタリングする。
5. テストリストが尽きるまで 2 から 4 を繰り返す。途中で気づいたケースは、テストリストに足す。

テストでは本物の Gemini・Firebase・GCP を呼ばない。外部は `juhacchu.testing.fakes`（`InMemoryBlobStore`、`RecordingTaskQueue`、`RecordingSummaryStore`、`FakeIdentityAdmin`、`FixedClock`、`FakeTokenVerifier`）に差し替える。AIを呼ぶ部分は `juhacchu.llm.port.Llm` の裏に置き、記録した応答を返す差し替え（`ScriptedLlm`、応答は `tests/llm_responses/`）でテストする。DB は本物の PostgreSQL（testcontainers の `pgvector/pgvector:pg17`）で試す。

## 守る約束

- 会社IDはリクエストのパラメータで受け取らない。トークンのカスタムクレーム `tenantId`・`role` と `users` の行から決める（設計書9章・11章）。
- 役割は `admin` / `approver` / `viewer` の3つ。`admin` は `approver` の操作もできる。
- すべての業務テーブルに `tenant_id` を持たせ、`ENABLE` と `FORCE ROW LEVEL SECURITY` の両方を付ける。ポリシーは `tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid`（USING と WITH CHECK の両方。NULLIF は、同じ接続で一度 SET LOCAL した後に値が '' になるため）。DB には必ず `juhacchu.db.engine.tenant_session` を通して触る（トランザクションごとに `SET LOCAL app.tenant_id` 相当を実行する。設計書8.1）。会社をまたぐ処理は `list_tenant_ids` で会社を列挙し、会社ごとに `tenant_session` を開く。
- DB ユーザーは `juhacchu_migrator`（テーブルの持ち主）、`juhacchu_app`（api・worker。`BYPASSRLS` なし）、`juhacchu_operator`（`BYPASSRLS`。手元のスクリプトのみ）の3つ。
- AIの呼び出し・外部への送信の間、DB のロックやトランザクションを握り続けない。段階は「受け取り（短いトランザクション）→ 処理（トランザクションの外）→ 書き込み（短いトランザクション）」の3つに分ける（設計書7.4）。
- Cloud Tasks・Firestore への送信は、必ず同じトランザクションで `outbox` に書いてから送る。タスク名は「注文ID・段階・試行番号」から決める。
- 各段階は冪等に書く（同じ段階を2回実行しても結果が同じ）。
- 引継ぎの期限（`lease_until`）: 読取（`extraction`）は10分、ほかの段階は3分。
- アップロードは1ファイル20MB・30ページまで。形式は PDF・PNG・JPEG・TIFF をファイルの中身で判定し、拡張子を信じない。
- `contract/openapi.json` と `contract/firestore.schema.json` は `make contract` で出力する。Firestore の文書は camelCase、API は snake_case。
- 時刻は UTC・tz 付きで扱い、`Clock` ポート経由で取る。

## 手元での動かし方

api は `/api` の下に置かれる（worker は根のまま）。`contract/openapi.json` は接頭辞なしのパスのまま。

```
docker compose up -d postgres                                   # リポジトリの根で
./infra/firestore/node_modules/.bin/firebase emulators:start \
    --project demo-juhacchu --only auth,firestore               # 別の端末で
uv run python scripts/dev.py setup    # 初回: DB ユーザー3つ・拡張・マイグレーション（juhacchu_migrator で実行）
uv run python scripts/dev.py seed     # 初回: 会社「大阪精機（開発用）」・取引先3社・品番5件・利用者3人（password123）
uv run python scripts/dev.py          # api :8000 / worker :8001 / 1分ごとの見回りを起動
```

`environment == "local"`（`JUHACCHU_ENVIRONMENT=local`。既定の値は無く、指定しないと起動しない。`scripts/dev.py` は `local` を設定する）のとき、GCS の代わりに `.local/blobs/`（`LocalBlobStore`）、Cloud Tasks の代わりに worker への HTTP（`HttpTaskQueue`）を使い、Firestore・Firebase Auth はエミュレータにつなぐ。足りないもの（DB・エミュレータ）は、起動前に名前を挙げて知らせて止まる。AI は既定で決まった応答（`JUHACCHU_LLM=canned`、手元だけで使える）。本物の Gemini を手元で使うときは `JUHACCHU_LLM=vertex` と `JUHACCHU_LLM_PROJECT`（Vertex AI を使える project）を設定する。確かめ方: Auth エミュレータの `signInWithPassword` で `sato@example.com` の ID トークンを取り、`POST http://127.0.0.1:8000/api/documents` に `tests/fixtures/order.pdf` を送る。

## 検査

`make check`（`lint` → `type` → `test`）を通す。lint は ruff、型は pyright（strict）、テストは pytest。

## 区切りの終わり

段2以降の計画は `docs/superpowers/plans/` に置き、`docs/backend/step-N/plan.md` は作らない（判断）。

1. `make check` を通す。
2. `contract/` を変えたら、`make contract` を実行し、`cd ../../apps/web && pnpm contract:gen && pnpm check` まで通す。
3. commit する。
4. 「作ったもの・確かめたテスト・計画から外れたこと」を報告して止まる。次の区切りは、ペアが報告を確認して指示してから始める。
