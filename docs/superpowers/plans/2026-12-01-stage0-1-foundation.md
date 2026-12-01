# 受発注AI 段0〜1（土台と通り道）実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新しいリポジトリ `juhacchu-ai` に、ハーネスを持ち込んだフロントの土台とステップ計画、契約（OpenAPI・Firestore の型）の初版、会社の分離・認証・アップロード・壊れないパイプラインの骨格（各段階は素通り）を作り、アップロードした注文書が「最終承認待ち」まで自動で進むところまでを本物のクラウドで動かす。

**Architecture:** モノレポ。`services/backend` は1つの Python パッケージ `juhacchu` から `api` と `worker` の2つの FastAPI アプリを作る。正本は Cloud SQL（PostgreSQL + RLS）で、Cloud Tasks・Firestore への送信はすべて `outbox` テーブル経由にする。外部サービスはすべて Protocol（ポート）の裏に置き、テストでは差し替える。フロントはこの計画ではハーネスの持ち込みとステップ計画の作成までで、画面の実装はフロントのエージェントがステップ計画に沿って並行して行う。

**Tech Stack:** Python 3.13 / uv / FastAPI / SQLAlchemy 2（psycopg 3、同期）/ Alembic / Pydantic v2 / pytest + testcontainers（`pgvector/pgvector:pg17`）/ ruff / pyright / firebase-admin / google-cloud-tasks / google-cloud-storage / pypdfium2 / Pillow ・ React 19 + TypeScript + Vite（ハーネス）/ pnpm 12 / Node 26 ・ Firebase（Auth・Firestore・Hosting）/ `@firebase/rules-unit-testing` ・ Cloud Run / Cloud Tasks / Cloud Scheduler / Cloud SQL / Cloud Storage

**Spec:** `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`（以下「設計書」）。各タスクは設計書の該当節を読んでから始める。

**この計画の範囲:** 設計書14章の段0（土台）と段1（通り道）。段2（受付・読取・承認・CSV）、段3（照合・在庫・回答）、段4〜5 は、この計画の完了後に、それぞれ別の計画として書く（契約の初版が実際に使われた結果を反映するため）。

## Global Constraints

- パッケージマネージャ: フロントは `pnpm` のみ（`npm` / `npx` は使わない。一時実行は `pnpm dlx`）。Python は `uv` のみ。
- Node.js 26 以上、pnpm 12、Python 3.13。
- 会社IDは**リクエストのパラメータで受け取らない**。API はトークンのカスタムクレーム `tenantId`・`role` と `users` の行から決める（設計書9章・11章）。
- 役割は `admin` / `approver` / `viewer` の3つ。`admin` は `approver` の操作もできる（設計書2章）。
- すべての業務テーブルに `tenant_id`。`ENABLE` と `FORCE ROW LEVEL SECURITY`。ポリシーは `tenant_id = current_setting('app.tenant_id', true)::uuid`（設計書8.1）。
- DBユーザーは `juhacchu_migrator`（テーブルの持ち主）、`juhacchu_app`（api・worker。`BYPASSRLS` なし）、`juhacchu_operator`（`BYPASSRLS`。手元のスクリプトのみ）の3つ。
- AIの呼び出し・外部への送信の間、DBのトランザクションを握らない（設計書7.4）。
- Cloud Tasks・Firestore への送信は、必ず同じトランザクションで `outbox` に書いてから送る（設計書7.4）。
- 引継ぎの期限: 読取（`extraction`）は10分、ほかの段階は3分（設計書7.4）。
- アップロード: 1ファイル20MBまで、30ページまで。形式は PDF・PNG・JPEG・TIFF をファイルの中身で判定する（設計書7.4・9章）。
- 本物の Gemini・Firebase・GCP をテストで呼ばない。外部はすべてポートの差し替え（fake）か、エミュレータ・コンテナで試す。
- UIの表示言語は日本語（`lang="ja"`）。時刻は Temporal、表示は `Asia/Tokyo`（設計書13.2）。
- コミットの最後に、セッションの指示にある Co-Authored-By の行を付ける。

## Review Focus

1. **同じ注文書を2回すばやくアップロードする**（ダブルクリック・同時送信）→ 注文は1件だけでき、2回目は既存の注文を返す。`(tenant_id, sha256)` の一意制約で守る。→ Task 8 のテスト `test_concurrent_duplicate_upload_creates_one_order`。
2. **暗号化された・壊れた・0ページの PDF** → 500 ではなく 400 と理由（`unreadable_pdf`）を返し、何も保存しない。→ Task 8 のテスト `test_rejects_encrypted_or_broken_pdf`。
3. **クレームはあるが `users` の行がない利用者**（招待の途中で失敗した等）→ API は 403。→ Task 6 のテスト `test_claims_without_user_row_is_forbidden`。
4. **同じ段階のタスクが同時に2回配信される**（Cloud Tasks は少なくとも1回の配信）→ 結果が確定するのは1回だけで、もう一方は捨てられる。→ Task 9 のテスト `test_concurrent_delivery_commits_once`。
5. **Firestore が落ちている間もパイプラインは止まらない** → 注文は最終承認待ちまで進み、`orderSummaries` は Firestore が戻ってから見回りで届く。→ Task 11 のテスト `test_summary_failure_does_not_block_pipeline`。

---

## ファイル構成（この計画で作るもの）

```
juhacchu-ai/
├── .gitignore  README.md  Makefile  pnpm-workspace.yaml  package.json  LICENSE
├── docker-compose.yml                 PostgreSQL(pgvector) と Firebase エミュレータ（手元の確認用）
├── contract/
│   ├── openapi.json                   FastAPI が出力（手で編集しない）
│   └── firestore.schema.json          Firestore の文書の JSON Schema（手で編集しない）
├── apps/web/                          ハーネスを持ち込んだ React SPA（Task 2〜4）
├── services/backend/
│   ├── AGENTS.md  pyproject.toml  Makefile  alembic.ini
│   ├── migrations/versions/0001_foundation.py
│   ├── scripts/export_contract.py
│   ├── src/juhacchu/
│   │   ├── settings.py                Settings（環境変数）
│   │   ├── ports.py                   BlobStore / TaskQueue / SummaryStore / IdentityAdmin / Clock
│   │   ├── db/engine.py               make_engine, tenant_session, list_tenant_ids
│   │   ├── db/models.py               SQLAlchemy のモデル
│   │   ├── auth/principal.py          Principal, Role, require_role
│   │   ├── auth/verifier.py           TokenVerifier, FirebaseTokenVerifier
│   │   ├── auth/dependencies.py       current_principal（FastAPI の依存）
│   │   ├── contract/api_schemas.py    設計書9章の全APIの入出力（Pydantic）
│   │   ├── contract/firestore_docs.py OrderSummaryDoc, ActivityDoc, MemberDoc
│   │   ├── users/service.py           invite_user, deactivate_user
│   │   ├── tenants/cli.py             会社を作る運営者スクリプト
│   │   ├── documents/validate.py      validate_upload, render_pages
│   │   ├── documents/ingest.py        ingest_document
│   │   ├── pipeline/stages.py         Stage, NEXT_STAGE, LEASE_SECONDS
│   │   ├── pipeline/handlers.py       StageHandler, PASSTHROUGH_HANDLERS
│   │   ├── pipeline/runner.py         claim, commit_result, run_stage
│   │   ├── pipeline/outbox.py         add_outbox, dispatch_outbox
│   │   ├── pipeline/sweeper.py        sweep
│   │   ├── summaries/build.py         build_order_summary, build_activity
│   │   ├── adapters/                  gcs.py, cloud_tasks.py, firestore.py, firebase_identity.py
│   │   ├── testing/fakes.py           ポートの fake（テストと架空データ版で使う）
│   │   ├── api/app.py                 create_api
│   │   └── worker/app.py              create_worker
│   └── tests/                         conftest.py と各テスト
└── infra/
    ├── firestore/firestore.rules  firestore.indexes.json  rules.test.ts  package.json
    └── deploy/README.md  setup.sh  deploy.sh  smoke.sh
```

---

### Task 1: リポジトリを作り、設計書と計画を最初のコミットにする

**Files:**
- Create: `.gitignore`, `README.md`, `LICENSE`, `Makefile`, `pnpm-workspace.yaml`, `package.json`, `docker-compose.yml`
- 既存: `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`, `docs/superpowers/plans/2026-12-01-stage0-1-foundation.md`

**Interfaces:**
- Produces: ルートの `make check`（後のタスクで中身を足す）。`pnpm-workspace.yaml` の packages は `apps/web` と `infra/firestore`。

- [ ] **Step 1: `git init -b main` を `juhacchu-ai/` で実行する**
- [ ] **Step 2: `.gitignore` を作る。** `node_modules/`, `dist/`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `playwright-report/`, `test-results/`, `.env*`, `*.local.*`, `.firebase/`, `.superpowers/` を含める。
- [ ] **Step 3: `README.md` を作る。** 1段落の説明、前提（Node 26・pnpm 12・Python 3.13・uv・Docker・firebase-tools）、`make check` と設計書へのリンクだけを書く。
- [ ] **Step 4: `LICENSE` を作る。** このリポジトリの MIT ライセンスに加え、`apps/web` に持ち込むハーネスの著作権表示（ハーネスの `LICENSE` の全文）を「Third-party: react-css-agent-harness」として残す。
- [ ] **Step 5: `docker-compose.yml` を作る。** `postgres`（`pgvector/pgvector:pg17`、ポート5432）だけ。Firebase エミュレータは `firebase emulators:start` で起動するので含めない。
- [ ] **Step 6: ルートの `Makefile` に `check:` を作る。** 中身は空のターゲット `backend-check web-check rules-check contract-check` を順に呼ぶ形にし、各ターゲットは後のタスクで埋める（今は `@echo skip`）。
- [ ] **Step 7: 確認する。** Run: `make check` / Expected: 4つの `skip` が出て終了コード0。
- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "chore: initialize juhacchu-ai repository with design spec and plan"
```

---

### Task 2: ハーネスを `apps/web` に持ち込み、品質ゲートが通る空の画面にする

**Files:**
- Create: `apps/web/**`（持ち込み元: `../react-css-agent-harness/`）
- Modify: `apps/web/package.json`, `apps/web/.claude/settings.json`, `apps/web/src/app/App.tsx`, `apps/web/index.html`

**Interfaces:**
- Produces: `apps/web` で `pnpm check` / `pnpm test` / `pnpm build` / `pnpm test:e2e` が通る状態。ルート `Makefile` の `web-check` は `cd apps/web && pnpm check && pnpm test && pnpm test:e2e`。

- [ ] **Step 1: 持ち込む。** 設計書13.1の「そのまま使う」「書き換える」のファイルを `apps/web/` にコピーする。加えて、動かすのに必要な `package.json`、`pnpm-lock.yaml`、`index.html`、`vite.config.ts`、`src/`（`main.tsx`、`html-elements.d.ts`、`vite-env.d.ts`、`test/setup.ts`、`app/App.tsx`、`app/App.css`、`app/App.test.tsx`）、`public/favicon.ico`、`.prettierrc`、`.prettierignore`、`.editorconfig`、`.node-version`、`.vscode/` をコピーする。「持ち込まない」に挙がったもの（`docs/meeting/`、`docs/feature-catalog.md`、`docs/prd.md`、`docs/spec/`、`docs/step-*`、`docs/css-ui/`、`.claude/settings.demo.json`、`.claude/hooks/narrate*`、`.claude/skills/demo-narration/`、`dist/`、`playwright-report/`、`test-results/`）はコピーしない。`step:technologies` / `step:focus` 用の `.claude/hooks/step-technologies.sh`・`technologies.tsv`・`focus-terminal.sh`・`technologies.test.sh` は持ち込む（判断）。
- [ ] **Step 2: `apps/web/package.json` を直す。** `name` を `@juhacchu/web` にする。`demo:claude` を削除する。`dependencies` に `react-router` を追加する（`pnpm add react-router`）。
- [ ] **Step 3: `apps/web/.claude/settings.json` を直す。** `permissions.allow` から `pnpm step:*` 以外で存在しない script を消し、`Bash(pnpm contract:gen)` と `Bash(pnpm contract:check)` を足す（Task 5 で作る script）。`"language": "日本語"` は残す。
- [ ] **Step 4: 空の画面にする。** `index.html` の `lang` を `ja`、`<title>` を `受発注AI` にする。`App.tsx` は `<main>` の中に `<h1>受発注AI</h1>` だけを返す。`App.test.tsx` を「見出し『受発注AI』が表示される」（`getByRole('heading', { name: '受発注AI' })`）に書き換える。
- [ ] **Step 5: 依存を入れる。** Run: `cd apps/web && pnpm install && pnpm exec playwright install chromium`
- [ ] **Step 6: 品質ゲートを通す。** Run: `pnpm check && pnpm test && pnpm build && pnpm test:e2e` / Expected: すべて成功（axe の違反0件、console のエラー0件、`@layer` の外の rule 0件）。
- [ ] **Step 7: ルート `Makefile` の `web-check` を埋め、`make check` が通ることを確かめる。**
- [ ] **Step 8: Commit**

```bash
git add apps/web Makefile
git commit -m "chore(web): bring in react-css-agent-harness as apps/web"
```

---

### Task 3: フロントのエージェント向けの指示と仕様を、このアプリ用に書く

**Files:**
- Modify: `apps/web/AGENTS.md`（`CLAUDE.md` は `AGENTS.md` への symlink のまま）
- Create: `apps/web/docs/prd.md`, `apps/web/docs/spec/ui-spec.md`, `apps/web/docs/css-ui/features.md`
- Copy: 提案書のモック3枚を `apps/web/docs/design/mock-office.png`, `mock-review.png`, `mock-orders.png` に置く（元: 提案書 docx の `word/media/image2.png`〜`image4.png`）

**Interfaces:**
- Consumes: 設計書2・3・7.2・8.2・10・13.2章。
- Produces: フロントのエージェントが読む正本。`ui-spec.md` の表記はステップ計画（Task 4）とテストがそのまま使う。

- [ ] **Step 1: `AGENTS.md` を書き換える。** 冒頭の1段落を次の内容に置き換える: 「日本語UIの受発注AI（AIオフィス・確認待ち・注文一覧・注文の確認・品番マスタと在庫・設定・ログイン）。ルーターは React Router を使い、画面ごとにURLを持たせる。データは `src/app/shared/data/` の『データの入口』だけから読む。入口は架空データ版と本物版があり、環境変数 `VITE_DATA_SOURCE`（`fixture` / `live`）で切り替える。単体テストと E2E は `fixture` で動かす。`contract/` から生成した型（`src/app/shared/contract/`）を手で編集しない。」 「TDD」「React」「Web UI」「ステップの終わり」の節は残す。「Web UI」の「画面の構成と表記は `docs/spec/ui-spec.md`」の参照はそのまま有効にする。
- [ ] **Step 2: `docs/prd.md` を書く。** 節: 1. 背景と課題（設計書1章の要約）、2. 対象ユーザーと役割（設計書2章の表）、3. 前提（事務所のPC、幅1280px以上を基準、200%拡大でもページ全体の横スクロールなし、Light/Dark、日本語）、4. 情報モデル（`OrderSummary` の各項目と、注文の `stage`・`status` の値と意味。設計書7.2をそのまま）、5. 係の状態の計算規則（設計書8.2の規則をそのまま）、6. 画面ごとの機能要件と受け入れ条件（設計書10.1〜10.7を、1要件1行の「〜できる」で書き、各要件に受け入れ条件を1つ以上付ける）。
- [ ] **Step 3: `docs/spec/ui-spec.md` を書く。** 表記の正本として、少なくとも次の表記を表にする（この表記をテストが使う）:

| 用途 | 表記 |
| --- | --- |
| ナビ | `AIオフィス` / `確認待ち` / `注文一覧` / `品番マスタ・在庫` / `設定` |
| 上部 | `注文書をアップロード`、検索欄のラベル `注文番号・取引先で検索` |
| 4つの数字 | `本日の受信` / `無修正承認率` / `確認待ち` / `平均処理時間` |
| 係の名前 | `受付係` / `読取係` / `照合係` / `在庫係` / `回答係` / `課長（あなた）`（viewer は `課長`） |
| 係の状態 | `作業中` / `確認待ち` / `完了` / `待機` |
| 同時進行 | `ほか{N}件` |
| 注文の状態 | `順番待ち` / `作業中` / `確認待ち` / `最終承認待ち` / `確定` / `差し戻し` / `失敗` |
| 右パネル | `確認待ち`、`確認を始める`、`活動ログ` |
| 確認画面 | `差し戻す` / `承認` / `修正して再計算` / `{N}行目を修正して承認` / `ほかの担当者が先に更新しました` |
| 一覧 | `すべて` / `処理中` / `確認待ち` / `確定` / `差し戻し`、`CSVを出力（確定 {N}件）`、`まとめて承認` |
| ログイン | `メールアドレス` / `パスワード` / `ログイン` |
| 空状態 | `確認待ちの注文はありません` / `注文はまだありません` |

  あわせて、領域ごとの構成と振る舞い（設計書10章）を、ハーネスの元の `ui-spec.md` と同じ書き方（HTML要素やCSSプロパティは規定しない）で書く。配置とトーンの参考として `docs/design/mock-*.png` を挙げる。
- [ ] **Step 4: `docs/css-ui/features.md` を書く。** ハーネスの元の一覧の形式で、このアプリで使う CSS / UI 機能と使う場所を挙げる: Container Queries（オフィスの机の並びと確認画面の2列）、`<dialog>` / Popover（係の注文一覧、アップロード）、View Transitions（画面遷移・一覧の並び替え）、`prefers-reduced-motion`（オフィスの動きを止める）、`light-dark()`（全体）、`@layer`（全体）。
- [ ] **Step 5: 書式を確かめる。** Run: `cd apps/web && pnpm format:check` / Expected: 成功（失敗したら `pnpm format` で直す）。
- [ ] **Step 6: Commit**

```bash
git add apps/web/AGENTS.md apps/web/docs
git commit -m "docs(web): rewrite agent instructions, PRD and UI spec for juhacchu-ai"
```

---

### Task 4: フロントのステップ計画 1〜6 を書く

**Files:**
- Create: `apps/web/docs/step-1/plan.md` 〜 `apps/web/docs/step-6/plan.md`

**Interfaces:**
- Consumes: Task 3 の `prd.md`・`ui-spec.md`、Task 5 の生成型（`src/app/shared/contract/api.d.ts`・`firestore.d.ts`）。
- Produces: フロントのエージェントに「`docs/step-N/plan.md` を実装して」と渡せる計画。

各ファイルはハーネスの形式（`## Goals` / `## Non-Goals` / `## Technologies` / `## Definition of Done`）で書く。Definition of Done には毎回「`pnpm build`・`pnpm test`・`pnpm check` が通る」「Light と Dark のスクリーンショットを Chrome DevTools MCP で確かめてある」「`ui-spec.md` の表記どおり」を入れる。

- [ ] **Step 1: step-1（画面の骨格）。** Goals: 左ナビ・上部・ルーター（`/` AIオフィス、`/reviews` 確認待ち、`/orders` 注文一覧、`/orders/:id/review` 注文の確認、`/master` 品番マスタ・在庫、`/settings` 設定、`/login` ログイン）、テーマの切替、ログイン画面の見た目、架空データ版の「データの入口」の型と空の実装（`src/app/shared/data/data-source.ts` に `DataSource` インターフェース、`fixture-data-source.ts`、`live-data-source.ts` は未実装で throw）。トークンの色をモックのトーン（主色は青）に合わせる。Non-Goals: 各画面の中身。DoD: 存在しないURLは AIオフィスへ戻る、ナビで今いる画面に `aria-current="page"` が付く、E2E の a11y 検査を全ルートで行う（`e2e/a11y/home.spec.ts` をルートの一覧で回す形に直す）。
- [ ] **Step 2: step-2（AIオフィス）。** Goals: 4つの数字、正面フラットのオフィス（3列×2行、SVGのキャラ、吹き出し、状態のラベル、`ほか{N}件`、机を押すとその係の注文一覧が開く、確認待ちの机は注文の確認へ、課長の机は確認待ちへ）、右の確認待ちパネルと活動ログ。係の状態は `prd.md` 5節の規則で `OrderSummary` の配列から計算する純粋関数 `deriveAgentStates(summaries, now): AgentState[]` を `src/app/shared/domain/agent-state.ts` に置く。Technologies: Container Queries、`<dialog>` または Popover、CSS アニメーション、`prefers-reduced-motion`。DoD: `deriveAgentStates` の単体テストが規則の4状態と「ほかN件」と10分の境界を網羅する、動きは AGENTS.md の「動きのある UI」の手順でフレームごとに確かめてある、机はキーボードだけで操作でき読み上げで「照合係、確認待ち、…」と読める。
- [ ] **Step 3: step-3（注文一覧と確認待ち）。** Goals: 一覧（状態の絞り込みと件数、検索、期間、列、確認待ちの行の強調、ページ送り）、確認待ち（`needs_review` と `awaiting_approval` を分けて表示、待ち時間の長い順、「問題なし」だけ選べる `まとめて承認` と、明細の要約と原本の縮小画像を並べた確認の画面）、`CSVを出力（確定 {N}件）` のボタン（架空データ版で出力の一覧に1件増える）。DoD: 「問題なし」でない注文はまとめて承認の選択肢に出ない。
- [ ] **Step 4: step-4（注文の確認）。** Goals: 左に原本（ページ画像、ページ送り、拡大）、右に段階の進み具合・ヘッダ項目と確信度・明細の表・候補の選択・止まった理由・回答の下書き、`差し戻す`（理由必須）・`承認`・`修正して再計算`・`{N}行目を修正して承認` の出し分け（計算に関わる項目は設計書7.2 規則5の表どおり）、版番号の衝突で `ほかの担当者が先に更新しました` を出して最新を表示し直す。在庫不足の明細では入荷予定と仮引当を参考に出し、回答納期を入力できる。DoD: ボタンの出し分けの単体テストが規則5の4分類を網羅する。
- [ ] **Step 5: step-5（品番マスタ・在庫、設定）。** Goals: 品番の一覧と検索（種類・製作日数・在庫数とその時点・仮引当数・入荷予定）、在庫の取り込みの画面（差分の表、読み取れなかった行、マスタにない品番、反映済みのCSV出力の選択、`反映`）、設定（確認の基準、CSVの列と文字コード、利用者の招待と停止。admin 以外には編集の操作を出さない）。
- [ ] **Step 6: step-6（本物版への切り替え）。** Goals: `live-data-source.ts` の実装（API は生成型の `openapi-fetch` クライアント、Firestore の `orderSummaries`・`activity` の購読を `useSyncExternalStore` で受ける）、Firebase Auth のログイン・ログアウト・トークンの取り直し（`getIdToken(true)`）、API の `401`/`403` でログイン画面へ戻す。Non-Goals: E2E を本物につなぐこと（E2E は `fixture` のまま）。DoD: `VITE_DATA_SOURCE=live` で手元のエミュレータと backend につないで、アップロードした注文が AIオフィスで動くことを確かめてある。画面ごとに分けて前倒ししてよい（設計書13.3）。
- [ ] **Step 7: Commit**

```bash
git add apps/web/docs/step-*
git commit -m "docs(web): add step plans 1-6 for the frontend agent"
```

---

### Task 5: バックエンドの土台、エージェント向けの指示、契約の初版と型の生成

**Files:**
- Create: `services/backend/pyproject.toml`, `services/backend/Makefile`, `services/backend/AGENTS.md`, `services/backend/src/juhacchu/{__init__,settings,ports}.py`, `services/backend/src/juhacchu/contract/{api_schemas,firestore_docs}.py`, `services/backend/src/juhacchu/api/app.py`, `services/backend/src/juhacchu/worker/app.py`, `services/backend/src/juhacchu/testing/fakes.py`, `services/backend/scripts/export_contract.py`, `services/backend/tests/{conftest,test_health,test_contract}.py`, `contract/openapi.json`, `contract/firestore.schema.json`
- Modify: `apps/web/package.json`（script `contract:gen`・`contract:check`、devDependencies `openapi-typescript`・`json-schema-to-typescript`・`openapi-fetch`）, ルート `Makefile`
- Create (生成物): `apps/web/src/app/shared/contract/api.d.ts`, `apps/web/src/app/shared/contract/firestore.d.ts`

**Interfaces:**
- Produces:
  - `juhacchu.ports`:
    - `class BlobStore(Protocol): def put(self, path: str, data: bytes, content_type: str) -> None; def signed_url(self, path: str, ttl_seconds: int) -> str`
    - `class TaskQueue(Protocol): def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None`（同じ `task_name` の二重登録は成功扱いで無視する）
    - `class SummaryStore(Protocol): def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None; def add_activity(self, tenant_id: UUID, event_id: UUID, doc: ActivityDoc) -> None; def put_member(self, tenant_id: UUID, uid: str, doc: MemberDoc) -> None`
    - `class IdentityAdmin(Protocol): def create_or_get_user(self, email: str, display_name: str) -> str（uid）; def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None; def send_password_setup(self, email: str) -> None; def disable_and_revoke(self, uid: str) -> None`
    - `class Clock(Protocol): def now(self) -> datetime`（UTC、tz付き）
  - `juhacchu.testing.fakes`: `InMemoryBlobStore`, `RecordingTaskQueue`（`.tasks: list[...]`、`fail_next: bool`）, `RecordingSummaryStore`（`.summaries`, `.activities`, `.members`, `fail: bool`）, `FakeIdentityAdmin`, `FixedClock`（`.advance(seconds)`）, `FakeTokenVerifier`（`issue(uid, tenant_id, role) -> str`）
  - `juhacchu.contract.api_schemas`: 設計書9章の全エンドポイントの入出力モデル。名前: `DocumentUploadResponse{document_id, order_id, receipt_no, duplicate}`, `OrderSummaryOut`, `OrderListResponse{items, total, page}`, `OrderDetail{id, receipt_no, version, stage, status, customer, order_number, requested_date, review_reasons, lines, pages: list[PageImage], reply_draft, stage_history}`, `OrderLineOut`, `MatchCandidate`, `LineEdit{line_no, product_id?, quantity?, unit?, raw_name?}`, `HeaderEdit{customer_id?, requested_date?, order_number?}`, `ApproveRequest{version, line_edits, header_edit?}`, `ApproveResponse{outcome: Literal['confirmed','resumed','recomputing'], order: OrderDetail}`, `BatchApproveRequest{items: list[{order_id, version}]}`, `BatchApproveResponse{confirmed: list[UUID], skipped: list[{order_id, reason}]}`, `RejectRequest{version, reason}`, `ExportOut`, `InventoryImportDraft`, `ApplyImportRequest{rows, as_of, reflected_export_ids}`, `TenantSettings`, `InviteRequest{email, role, display_name}`, `UserOut{uid, email, role, display_name, active}`, `ErrorOut{code, message}`
  - `juhacchu.contract.firestore_docs`: `OrderSummaryDoc{receiptNo, customerName, receivedAt, source, lineCount, amount, stage, status, progressText, reviewReason, updatedAt}`, `ActivityDoc{at, agentId, orderId, message}`, `MemberDoc{active, role}`（フィールド名は設計書8.2のとおり camelCase）
  - `create_api(deps: ApiDeps) -> FastAPI`, `create_worker(deps: WorkerDeps) -> FastAPI`。`ApiDeps` / `WorkerDeps` はポートとエンジンと `Settings` を持つ dataclass。
  - apps/web: `pnpm contract:gen`（`contract/` から `src/app/shared/contract/*.d.ts` を生成）, `pnpm contract:check`（生成し直して `git diff --exit-code` ）。

- [ ] **Step 1: uv のプロジェクトを作る。** `services/backend/pyproject.toml`: パッケージ `juhacchu`（src レイアウト）、Python `>=3.13`、依存は Tech Stack の Python のもの、dev に `pytest`, `testcontainers[postgres]`, `ruff`, `pyright`, `httpx`。ruff は `select = ["E","F","I","B","UP","SIM"]`、pyright は `strict`。
- [ ] **Step 2: `services/backend/Makefile` を作る。** `check: lint type test`。`lint` は `uv run ruff check . && uv run ruff format --check .`、`type` は `uv run pyright`、`test` は `uv run pytest -q`。`contract:` は `uv run python scripts/export_contract.py`。
- [ ] **Step 3: `services/backend/AGENTS.md` を書く。** 設計書13.4の内容を、ハーネスの AGENTS.md と同じ調子で書く: このサービスの説明、TDD の手順（ハーネスの TDD 節と同じ5手順）、守る約束（Global Constraints のうちバックエンドに関わるもの全部）、テストでは本物の外部サービスを呼ばず `juhacchu.testing.fakes` を使うこと、区切りの終わり（`make check` を通す → `contract/` を変えたら `make contract` と `cd ../../apps/web && pnpm contract:gen && pnpm check` → commit → 「作ったもの・確かめたテスト・計画から外れたこと」を報告して止まる）。
- [ ] **Step 4: 失敗するテストを書く。**

```python
# tests/test_health.py
def test_api_health(api_client):
    r = api_client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

def test_worker_health(worker_client):
    assert worker_client.get("/health").json() == {"status": "ok"}

# tests/test_contract.py
def test_openapi_lists_every_spec_endpoint(api_app):
    paths = api_app.openapi()["paths"]
    for p in ["/documents", "/orders", "/orders/{order_id}", "/orders/{order_id}/approve",
              "/orders/approve-batch", "/orders/{order_id}/reject", "/orders/{order_id}/retry",
              "/exports", "/exports/{export_id}.csv", "/products", "/inventory", "/customers",
              "/inventory/imports", "/inventory/imports/{import_id}", "/inventory/imports/{import_id}/apply",
              "/settings", "/users/invite", "/users/{uid}/deactivate"]:
        assert p in paths, p

def test_unimplemented_endpoints_return_501(api_client, auth_headers_approver):
    assert api_client.get("/orders", headers=auth_headers_approver).status_code == 501

def test_exported_contract_is_up_to_date():
    # scripts/export_contract.py の出力が contract/ のファイルと一致する
    ...
```

  `conftest.py` に `api_app` / `api_client` / `worker_client` を fake のポートで組み立てる fixture を置く（DB は Task 6 まで `None` でよい）。`auth_headers_approver` は Task 6 で中身を入れるので、この時点では `test_unimplemented_endpoints_return_501` に `@pytest.mark.skip(reason="Task 6")` を付ける。
- [ ] **Step 5: 失敗を確かめる。** Run: `cd services/backend && uv run pytest -q` / Expected: import エラーで FAIL。
- [ ] **Step 6: 実装する。** `ports.py`、`fakes.py`、`api_schemas.py`、`firestore_docs.py`、`create_api`（`/health` と、9章の全ルートを `response_model` 付きで登録し、本体は `HTTPException(501)` を投げるだけ）、`create_worker`（`/health` のみ）、`export_contract.py`（`create_api(...).openapi()` を `contract/openapi.json` に、`OrderSummaryDoc`・`ActivityDoc`・`MemberDoc` の `model_json_schema()` を1つにまとめて `contract/firestore.schema.json` に、どちらもキー順を固定して書く）。`test_exported_contract_is_up_to_date` は一時ディレクトリに書き出して比較する。
- [ ] **Step 7: 契約を書き出し、テストを通す。** Run: `make contract && make check` / Expected: すべて PASS（skip 1件）。
- [ ] **Step 8: フロントの型を生成する。** `apps/web/package.json` に `"contract:gen": "openapi-typescript ../../contract/openapi.json -o src/app/shared/contract/api.d.ts && json2ts -i ../../contract/firestore.schema.json -o src/app/shared/contract/firestore.d.ts"` と `"contract:check": "pnpm contract:gen && git diff --exit-code -- src/app/shared/contract"` を足す。生成物は prettier と eslint の対象から外す（`.prettierignore` と `eslint.config.js` の `globalIgnores`）。Run: `cd apps/web && pnpm contract:gen && pnpm check` / Expected: 成功。
- [ ] **Step 9: ルート `Makefile` の `backend-check`（`$(MAKE) -C services/backend check`）と `contract-check`（`$(MAKE) -C services/backend contract && cd apps/web && pnpm contract:check`）を埋める。** Run: `make check` / Expected: 成功。
- [ ] **Step 10: Commit**

```bash
git add services/backend contract apps/web Makefile
git commit -m "feat(backend): scaffold api/worker apps, ports, and contract v1 with web type generation"
```

---

### Task 6: DB のスキーマ、RLS、認証と会社の文脈

**Files:**
- Create: `services/backend/alembic.ini`, `services/backend/migrations/env.py`, `services/backend/migrations/versions/0001_foundation.py`, `services/backend/src/juhacchu/db/{engine,models}.py`, `services/backend/src/juhacchu/auth/{principal,verifier,dependencies}.py`, `services/backend/tests/{test_rls,test_auth}.py`
- Modify: `services/backend/tests/conftest.py`, `services/backend/src/juhacchu/api/app.py`

**Interfaces:**
- Consumes: Task 5 の `ApiDeps`, `FakeTokenVerifier`。
- Produces:
  - テーブル（段0〜1で使うものだけ。ほかは後の計画で足す）: `tenants(id uuid, name, settings jsonb, next_receipt_no int)`, `users(id text, tenant_id, email, role, display_name, active bool)`, `documents(id, tenant_id, source, storage_path, content_type, page_count, sha256, received_at, UNIQUE(tenant_id, sha256))`, `orders(id, tenant_id, receipt_no, document_id, stage, status, version int, lease_until timestamptz, review_reasons jsonb, ever_flagged bool, human_edited bool, created_at, updated_at, UNIQUE(tenant_id, receipt_no))`, `stage_runs(id, tenant_id, order_id, stage, attempt, started_at, finished_at, outcome text NULL ('committed'|'discarded'|'failed'), output jsonb, error text)`, `outbox(id, tenant_id, kind text ('task'|'summary'|'activity'), order_id, stage, attempt, task_name, payload jsonb, created_at, sent_at, last_error)`
  - 関数 `list_tenant_ids() RETURNS SETOF uuid`（`SECURITY DEFINER`、所有者 `juhacchu_migrator`、`juhacchu_app` に EXECUTE のみ）。テナントをまたぐ見回りは、この関数で会社を列挙し、会社ごとに `tenant_session` で処理する（RLS を迂回しない・判断）。
  - `juhacchu.db.engine`: `make_engine(url: str) -> Engine`, `@contextmanager tenant_session(engine: Engine, tenant_id: UUID) -> Iterator[Session]`（トランザクションを始め、`SET LOCAL app.tenant_id`、正常終了で commit、例外で rollback）, `list_tenant_ids(engine: Engine) -> list[UUID]`
  - `juhacchu.auth.principal`: `Role = Literal["admin","approver","viewer"]`, `@dataclass(frozen=True) class Principal: uid: str; tenant_id: UUID; role: Role`, `def require_role(minimum: Role) -> Callable[..., Principal]`（FastAPI の依存。順位は viewer < approver < admin）
  - `juhacchu.auth.verifier`: `class Claims(TypedDict): uid: str; tenantId: str | None; role: str | None`, `class TokenVerifier(Protocol): def verify(self, token: str) -> Claims`（無効なトークンは `InvalidToken` を投げる）, `FirebaseTokenVerifier`
  - `juhacchu.auth.dependencies`: `current_principal`（`Authorization: Bearer` → verify → クレームの欠け・`users` の行なし・`active=false`・クレームと行の会社や役割の食い違いはすべて 403、トークン無効は 401。役割は `users.role` を正とする）

- [ ] **Step 1: 失敗するテストを書く（RLS）。** `conftest.py` に、testcontainers で `pgvector/pgvector:pg17` を1回だけ起動し、3つのDBユーザーを作り、`juhacchu_migrator` で `alembic upgrade head` を実行する session fixture を置く。`app_engine` は `juhacchu_app` で、`operator_engine` は `juhacchu_operator` でつなぐ。`make_tenant(name) -> UUID` は operator で作る。

```python
# tests/test_rls.py
def test_tenant_sees_only_own_rows(app_engine, make_tenant, make_order):
    a, b = make_tenant("A"), make_tenant("B")
    make_order(a); make_order(b)
    with tenant_session(app_engine, a) as s:
        assert {o.tenant_id for o in s.scalars(select(Order))} == {a}

def test_no_tenant_set_returns_no_rows(app_engine, make_tenant, make_order):
    make_order(make_tenant("A"))
    with app_engine.begin() as c:
        assert c.execute(text("select count(*) from orders")).scalar() == 0

def test_cannot_insert_row_for_other_tenant(app_engine, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    with pytest.raises(DBAPIError):
        with tenant_session(app_engine, a) as s:
            s.execute(insert(Order).values(tenant_id=b, ...))

def test_force_rls_applies_to_table_owner(migrator_engine, make_tenant, make_order):
    make_order(make_tenant("A"))
    with migrator_engine.begin() as c:
        assert c.execute(text("select count(*) from orders")).scalar() == 0

def test_list_tenant_ids_returns_ids_only(app_engine, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    assert set(list_tenant_ids(app_engine)) >= {a, b}
```

- [ ] **Step 2: 失敗するテストを書く（認証）。**

```python
# tests/test_auth.py
def test_missing_token_is_401(api_client): assert api_client.get("/orders").status_code == 401
def test_invalid_token_is_401(api_client): ...
def test_claims_without_tenant_is_403(api_client, verifier): ...
def test_claims_without_user_row_is_forbidden(api_client, verifier, make_tenant):  # Review Focus 3
    t = make_tenant("A")
    token = verifier.issue("u-ghost", t, "approver")
    assert api_client.get("/orders", headers={"Authorization": f"Bearer {token}"}).status_code == 403
def test_inactive_user_is_403(...): ...
def test_claim_tenant_mismatch_with_user_row_is_403(...): ...
def test_viewer_cannot_call_approver_endpoint(...):  # POST /documents は approver 以上
    assert r.status_code == 403
def test_admin_can_call_approver_endpoint(...): ...
```

  Task 5 で skip にした `test_unimplemented_endpoints_return_501` の skip を外す。
- [ ] **Step 3: 失敗を確かめる。** Run: `uv run pytest tests/test_rls.py tests/test_auth.py -q` / Expected: FAIL。
- [ ] **Step 4: マイグレーションを書く。** `0001_foundation.py` で上の6テーブル、各テーブルの `ENABLE`/`FORCE ROW LEVEL SECURITY` と `USING`/`WITH CHECK` 両方のポリシー（`tenants` は `id = current_setting('app.tenant_id', true)::uuid`）、`juhacchu_app` への SELECT/INSERT/UPDATE 権限（DELETE は与えない・判断）、`list_tenant_ids()` を作る。ロールの作成はマイグレーションに含めず、`infra/deploy/setup.sh` とテストの fixture で行う。
- [ ] **Step 5: `engine.py`・`models.py`・`principal.py`・`verifier.py`・`dependencies.py` を実装し、`create_api` の全ルートに `current_principal` と `require_role` を付ける**（`/health` を除く。9章の権限の列どおり）。
- [ ] **Step 6: テストを通す。** Run: `make check` / Expected: PASS。
- [ ] **Step 7: Commit**

```bash
git add services/backend
git commit -m "feat(backend): schema with forced RLS, tenant sessions, and token-based principals"
```

---

### Task 7: 会社の作成、利用者の招待と停止

**Files:**
- Create: `services/backend/src/juhacchu/tenants/cli.py`, `services/backend/src/juhacchu/users/service.py`, `services/backend/src/juhacchu/adapters/firebase_identity.py`, `services/backend/tests/test_users.py`
- Modify: `services/backend/src/juhacchu/api/app.py`（`POST /users/invite`, `POST /users/{uid}/deactivate` を実装）

**Interfaces:**
- Consumes: `IdentityAdmin`, `SummaryStore.put_member`, `tenant_session`, `require_role("admin")`。
- Produces:
  - `invite_user(session: Session, identity: IdentityAdmin, summaries: SummaryStore, *, tenant_id: UUID, email: str, role: Role, display_name: str) -> UserOut`
  - `deactivate_user(engine: Engine, identity: IdentityAdmin, summaries: SummaryStore, *, tenant_id: UUID, uid: str) -> UserOut`
  - CLI: `uv run python -m juhacchu.tenants.cli create --name <会社名> --admin-email <email>`（`juhacchu_operator` の接続文字列 `OPERATOR_DATABASE_URL` を使い、会社と最初の admin を作る）

- [ ] **Step 1: 失敗するテストを書く。**

```python
def test_invite_creates_user_sets_claims_and_member(api_client, admin_headers, identity, summaries):
    r = api_client.post("/users/invite", json={"email": "k@example.com", "role": "approver", "display_name": "課長"}, headers=admin_headers)
    assert r.status_code == 201
    uid = r.json()["uid"]
    assert identity.claims[uid] == {"tenantId": str(TENANT_A), "role": "approver"}
    assert identity.password_setup_sent == ["k@example.com"]
    assert summaries.members[(TENANT_A, uid)].active is True

def test_invite_is_idempotent_for_same_email(...): ...  # 2回呼んでも users は1行
def test_approver_cannot_invite(...): assert r.status_code == 403
def test_cannot_deactivate_user_of_other_tenant(...): assert r.status_code == 404
def test_deactivate_blocks_api_immediately(api_client, ...):
    # 停止前に発行したトークンで、停止後の API は 403
def test_deactivate_order_db_then_member_then_identity(...):
    # summaries.put_member が失敗しても users.active は false のまま（API は止まる）、
    # 再実行で members と identity が揃う
```

- [ ] **Step 2: 失敗を確かめる。** Run: `uv run pytest tests/test_users.py -q` / Expected: FAIL。
- [ ] **Step 3: 実装する。** 停止の順番は (1) `users.active=false` を commit、(2) `put_member(active=False)`、(3) `disable_and_revoke`。(2)(3) が失敗したら 502 を返し、再実行で揃うようにする（各操作は冪等）。`FirebaseIdentityAdmin` は firebase-admin の `create_user` / `get_user_by_email` / `set_custom_user_claims` / `generate_password_reset_link`（メール送信は Firebase の「パスワード再設定」メールのテンプレートを使う）/ `update_user(disabled=True)` / `revoke_refresh_tokens` で実装する（テストでは使わない）。
- [ ] **Step 4: テストを通す。** Run: `make check` / Expected: PASS。
- [ ] **Step 5: Commit**

```bash
git add services/backend
git commit -m "feat(backend): tenant creation CLI, user invitation and immediate deactivation"
```

---

### Task 8: 注文書のアップロード

**Files:**
- Create: `services/backend/src/juhacchu/documents/{validate,ingest}.py`, `services/backend/src/juhacchu/adapters/gcs.py`, `services/backend/tests/test_upload.py`, `services/backend/tests/fixtures/{order.pdf,two_pages.pdf,order.png,order.tiff,encrypted.pdf,broken.pdf,not_image.txt}`
- Modify: `services/backend/src/juhacchu/api/app.py`（`POST /documents`）

**Interfaces:**
- Consumes: `BlobStore`, `tenant_session`, `Principal`, Task 9 の `add_outbox`（この時点では Task 9 で作る関数を先に使うので、Task 8 の Step 3 で `pipeline/outbox.py` に `add_outbox` だけを作る）。
- Produces:
  - `validate_upload(data: bytes, *, max_bytes: int = 20 * 1024 * 1024, max_pages: int = 30) -> DetectedFile`（`DetectedFile(kind: Literal['pdf','png','jpeg','tiff'], page_count: int)`。違反は `UploadRejected(code)` を投げる。code は `too_large` / `too_many_pages` / `unsupported_type` / `unreadable_pdf` / `empty`）
  - `render_pages(data: bytes, kind: str) -> list[bytes]`（各ページの PNG。PDF は pypdfium2 で 200dpi 相当、TIFF は Pillow で全フレーム）
  - `ingest_document(session: Session, blobs: BlobStore, *, tenant_id: UUID, data: bytes, filename: str, source: Literal['upload','email']) -> DocumentUploadResponse`
  - `add_outbox(session: Session, *, tenant_id: UUID, kind: Literal['task','summary','activity'], order_id: UUID, stage: str | None, attempt: int | None, payload: dict[str, object]) -> None`（`kind='task'` のとき `task_name = f"{order_id}-{stage}-{attempt}"`）

- [ ] **Step 1: 失敗するテストを書く。**

```python
def test_upload_pdf_creates_document_order_and_task(api_client, approver_headers, blobs, db):
    r = api_client.post("/documents", files={"file": ("o.pdf", PDF, "application/pdf")}, headers=approver_headers)
    assert r.status_code == 201
    body = r.json()
    assert body["receipt_no"] == 1 and body["duplicate"] is False
    order = db.order(body["order_id"])
    assert (order.stage, order.status, order.version) == ("intake", "queued", 1)
    assert blobs.keys() >= {f"tenants/{TENANT_A}/documents/{body['document_id']}/original.pdf",
                            f"tenants/{TENANT_A}/documents/{body['document_id']}/pages/1.png"}
    assert [(o.kind, o.stage, o.attempt) for o in db.outbox()] == [("task", "intake", 1), ("summary", None, None), ("activity", None, None)]

def test_receipt_no_increments_per_tenant(...): ...      # A: 1,2  B: 1
def test_same_file_twice_returns_existing_order(...):    # 200、duplicate=True、注文は1件
def test_concurrent_duplicate_upload_creates_one_order(...):  # Review Focus 1: 2スレッドで同時に送り、注文は1件
def test_rejects_encrypted_or_broken_pdf(...):           # Review Focus 2: 400 と code="unreadable_pdf"、blobs も DB も空
def test_rejects_over_20mb(...): ...                     # 400 too_large
def test_rejects_31_pages(...): ...                      # 400 too_many_pages
def test_rejects_text_file_renamed_to_pdf(...): ...      # 400 unsupported_type（拡張子を信じない）
def test_tiff_multi_page_renders_each_page(...): ...
def test_viewer_cannot_upload(...): assert r.status_code == 403
```

- [ ] **Step 2: 失敗を確かめる。** Run: `uv run pytest tests/test_upload.py -q` / Expected: FAIL。
- [ ] **Step 3: 実装する。** 順番は「検証 → ページの画像化 → Blob への保存（パスは `document_id` で決まるので、再実行しても上書きで済む）→ 短いトランザクションで `documents`・`orders`（`tenants.next_receipt_no` を `UPDATE ... RETURNING` で採番）・`outbox` を書く」。`(tenant_id, sha256)` の一意制約違反を捕まえたら、既存の注文を読み直して `duplicate=True` で返す。Blob に保存してから DB に書くので、DB が失敗すると Blob に孤児が残るが許容する（判断。後の計画で掃除を足すかを決める）。
- [ ] **Step 4: テストを通す。** Run: `make check` / Expected: PASS。
- [ ] **Step 5: Commit**

```bash
git add services/backend
git commit -m "feat(backend): document upload with validation, page rendering, dedupe and outbox"
```

---

### Task 9: パイプラインの段階の実行（受け取り・処理・書き込み）

**Files:**
- Create: `services/backend/src/juhacchu/pipeline/{stages,handlers,runner}.py`, `services/backend/tests/test_runner.py`
- Modify: `services/backend/src/juhacchu/worker/app.py`（`POST /internal/tasks/{stage}`）

**Interfaces:**
- Consumes: `tenant_session`, `add_outbox`, `Clock`。
- Produces:
  - `class Stage(StrEnum): intake, extraction, matching, allocation, reply, done`
  - `NEXT_STAGE: dict[Stage, Stage]`（intake→extraction→matching→allocation→reply→done）
  - `LEASE_SECONDS: dict[Stage, int] = {extraction: 600, その他: 180}`
  - `@dataclass class StageContext: tenant_id: UUID; order_id: UUID; stage: Stage; attempt: int`
  - `@dataclass class StageResult: output: dict[str, object]; review_reasons: list[str]; progress_text: str | None`
  - `class StageHandler(Protocol): def __call__(self, ctx: StageContext) -> StageResult`
  - `PASSTHROUGH_HANDLERS: dict[Stage, StageHandler]`（各段階、`StageResult(output={}, review_reasons=[], progress_text=None)` を返す。段2以降で本物に差し替える）
  - `claim(engine, tenant_id, order_id, stage, now) -> Claimed(attempt) | AlreadyDone | Busy`
  - `commit_result(engine, ctx: StageContext, result: StageResult, now) -> Literal['committed','discarded']`
  - `run_stage(deps: WorkerDeps, *, tenant_id, order_id, stage, retry_count: int, max_attempts: int, crash: CrashHook = no_crash) -> Literal['committed','discarded','already_done','busy','retry','failed']`
  - `CrashHook = Callable[[Literal['after_claim','after_commit']], None]`（テストで `SimulatedCrash` を投げ、落ちた状態を作るための差し込み口。本番は何もしない）
  - worker のエンドポイント: 本文 `{"tenant_id","order_id","stage"}`、ヘッダ `X-CloudTasks-TaskRetryCount`。結果の HTTP: committed/discarded/already_done/failed は 200、busy/retry は 503（Cloud Tasks に再配信させる）。

規則（設計書7.2・7.4 から）:
- `claim`: 注文が `stage` にあり、`status='queued'`、または `status='processing'` かつ `lease_until < now` なら、`status='processing'`、`lease_until = now + LEASE_SECONDS[stage]`、`stage_runs` に新しい行（`attempt = 既存の最大 + 1`）を書いて `Claimed`。段階がすでに先に進んでいれば `AlreadyDone`。期限内の `processing` なら `Busy`。
- `commit_result`: `orders.stage == ctx.stage and status == 'processing'` かつ、その注文の最新の `stage_runs.attempt == ctx.attempt` のときだけ書く。`review_reasons` が空なら次の段階へ（`status='queued'`、`version += 1`、`lease_until=NULL`、`outbox` に次の段階の task・summary・activity）。次の段階が `done` なら `status='awaiting_approval'` にし、task は書かない。`review_reasons` があれば `status='needs_review'`、`ever_flagged=true`。どちらも `stage_runs.outcome='committed'`。条件に合わなければ `stage_runs.outcome='discarded'` にして `'discarded'`。
- `run_stage`: handler が例外を投げたとき、`retry_count + 1 >= max_attempts` なら `status='failed'`・`outcome='failed'`・`error` を書いて summary/activity を outbox に足し `'failed'`、そうでなければ `lease_until=now` に戻して `'retry'`。

- [ ] **Step 1: 失敗するテストを書く。**

```python
def test_passthrough_pipeline_reaches_awaiting_approval(run_all, uploaded_order):
    run_all(uploaded_order)       # outbox の task を順に run_stage へ渡すテスト用の補助
    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert db.committed_stages(uploaded_order) == ["intake","extraction","matching","allocation","reply"]

def test_redelivery_after_commit_is_already_done(...): ...
def test_busy_when_lease_not_expired(...): ...                   # 503
def test_lease_expired_processing_is_taken_over(...): ...        # 新しい attempt で committed
def test_stale_attempt_result_is_discarded(...): ...             # 古い attempt の commit は discarded、注文は新しい attempt の結果
def test_concurrent_delivery_commits_once(...):                  # Review Focus 4: 2スレッドで同じ段階を run_stage、committed は1回
def test_needs_review_stops_pipeline(...):                       # handler が review_reasons を返すと needs_review、次の task なし、ever_flagged
def test_handler_error_retries_then_fails_on_last_attempt(...):  # max_attempts=3: retry_count 0,1 は 'retry'、2 で 'failed'
def test_extraction_lease_is_10_minutes_others_3(...): ...
def test_version_increments_on_each_transition(...): ...
def test_worker_endpoint_maps_outcomes_to_http(...): ...          # busy/retry→503、それ以外→200
```

- [ ] **Step 2: 失敗を確かめる。** Run: `uv run pytest tests/test_runner.py -q` / Expected: FAIL。
- [ ] **Step 3: 実装する。** `claim` と `commit_result` は、それぞれ `tenant_session` の1トランザクションで、注文の行を `SELECT ... FOR UPDATE` してから判定する（短いので行ロックでよい）。handler の呼び出しは、どちらのトランザクションの外で行う。
- [ ] **Step 4: テストを通す。** Run: `make check` / Expected: PASS。
- [ ] **Step 5: Commit**

```bash
git add services/backend
git commit -m "feat(backend): lease-based stage runner with conditional commits and retry handling"
```

---

### Task 10: outbox の送信と見回り、worker を止めても再開すること

**Files:**
- Create: `services/backend/src/juhacchu/pipeline/sweeper.py`, `services/backend/src/juhacchu/adapters/cloud_tasks.py`, `services/backend/tests/{test_outbox,test_crash_recovery}.py`
- Modify: `services/backend/src/juhacchu/pipeline/outbox.py`（Task 8 で作った `add_outbox` に `dispatch_outbox` を足す）, `services/backend/src/juhacchu/worker/app.py`（`POST /internal/sweep`）, `services/backend/src/juhacchu/pipeline/runner.py`（commit の後に、その注文の outbox をすぐ送る）, `services/backend/tests/conftest.py`（`world` fixture）

**Interfaces:**
- Consumes: `TaskQueue`, `SummaryStore`, `list_tenant_ids`, `tenant_session`, `run_stage`, `CrashHook`。
- Produces:
  - `dispatch_outbox(engine, queue: TaskQueue, summaries: SummaryStore, *, tenant_id: UUID, order_id: UUID | None = None, limit: int = 100) -> int`（未送信の行を古い順に送り、成功した行の `sent_at` を埋める。失敗した行は `last_error` を書いて残し、次の行へ進む。kind ごとの送り先: task→`queue.enqueue(task_name, "/internal/tasks/{stage}", payload)`、summary→`put_order_summary`、activity→`add_activity`）
  - `sweep(deps: WorkerDeps, now: datetime) -> SweepReport(dispatched: int, requeued: int)`（会社ごとに、(1) `dispatch_outbox`、(2) `status='processing' and lease_until < now` の注文について、その段階の task を `attempt = 最新+1` で outbox に足してから送る）
  - worker: `POST /internal/sweep`（Cloud Scheduler から1分ごと）
  - `CloudTasksQueue`（`google-cloud-tasks`。`AlreadyExists` は成功扱い。OIDC トークンを worker のサービスアカウントで付ける）

- [ ] **Step 0: `conftest.py` に `world` fixture を作る。** 1つの会社・fake のポート・`FixedClock`・本物の PostgreSQL をまとめ、`upload()`、`deliver_next(crash_at=None)`（`RecordingTaskQueue` の先頭の task を `run_stage` に渡す。`crash_at` を渡すとその地点で `SimulatedCrash` を投げる CrashHook を使う）、`redeliver_and_sweep_until_idle()`（未処理の task がなくなるまで、配信と `sweep` を繰り返す。各回で `clock.advance(1)`）、`sweep()`、`order()`、`order_id`、`committed_count_per_stage()`、`queue`、`summaries`、`clock` を持つ。Task 9 の `run_all` はこの `world` で置き換えてよい。

```python
def test_dispatch_marks_sent_and_enqueues_with_deterministic_name(...):
    assert queue.tasks[0].task_name == f"{order_id}-intake-1"
def test_duplicate_enqueue_is_treated_as_success(...): ...
def test_failed_row_is_kept_with_error_and_others_continue(...): ...
def test_sweep_iterates_all_tenants(...): ...
```

- [ ] **Step 2: 失敗するテストを書く（段1の合格条件・設計書7.4）。**

```python
def test_recovers_from_crash_after_claim(world):
    # (a) 受け取りで processing を書いた直後に落ちる
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(181)          # intake の期限(180秒)を過ぎる
    world.redeliver_and_sweep_until_idle()
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage() == {s: 1 for s in ["intake","extraction","matching","allocation","reply"]}

def test_recovers_from_crash_after_commit_before_dispatch(world):
    # (b) 書き込みを確定した直後、outbox を送る前に落ちる
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_commit")
    assert world.queue.tasks_for_stage("extraction") == []     # まだ送られていない
    world.sweep()                                              # 見回りが送り残しを送る
    world.redeliver_and_sweep_until_idle()
    assert world.order().status == "awaiting_approval"
    assert world.committed_count_per_stage() == {s: 1 for s in ["intake","extraction","matching","allocation","reply"]}
```

  補足: 設計書の合格条件の「仮引当が1回分だけ残る」は、仮引当を作る在庫係が段3で入るので、この計画では「各段階の確定が1回だけ」で代える。段3の計画で、同じ2か所の停止テストに仮引当の件数の確認を足す。
- [ ] **Step 3: 失敗を確かめる。** Run: `uv run pytest tests/test_outbox.py tests/test_crash_recovery.py -q` / Expected: FAIL。
- [ ] **Step 4: 実装する。**
- [ ] **Step 5: テストを通す。** Run: `make check` / Expected: PASS。
- [ ] **Step 6: Commit**

```bash
git add services/backend
git commit -m "feat(backend): outbox dispatch and sweeper with crash-recovery guarantees"
```

---

### Task 11: Firestore への表示用の書き込みと、セキュリティルール

**Files:**
- Create: `services/backend/src/juhacchu/summaries/build.py`, `services/backend/src/juhacchu/adapters/firestore.py`, `services/backend/tests/test_summaries.py`, `infra/firestore/{firestore.rules,firestore.indexes.json,rules.test.ts,package.json,vitest.config.ts}`, `firebase.json`（リポジトリのルート）
- Modify: `services/backend/src/juhacchu/pipeline/runner.py`・`documents/ingest.py`（outbox の summary・activity の payload を `build_order_summary`・`build_activity` で作る）, ルート `Makefile`（`rules-check`）

**Interfaces:**
- Consumes: `OrderSummaryDoc`, `ActivityDoc`, `MemberDoc`, `add_outbox`, `dispatch_outbox`。
- Produces:
  - `build_order_summary(order: Order, document: Document, now: datetime) -> OrderSummaryDoc`（段1では `customerName=None`、`lineCount=0`、`amount=None`。`progressText` は `processing` のとき係の作業の一言（例: 読取なら `"{page_count}枚を読取中"`）、`reviewReason` は `review_reasons` の先頭）
  - `build_activity(order: Order, stage: Stage, event: Literal['received','started','completed','needs_review','failed'], now) -> ActivityDoc`（`agentId` は段階名、`message` の例: `"#1042 を受信しました"`）
  - `FirestoreSummaryStore`（`tenants/{t}/orderSummaries/{orderId}`、`tenants/{t}/activity/{eventId}`、`tenants/{t}/members/{uid}` に `set`。同じ id への再送は上書きで冪等）
  - ルール（設計書8.2）:

```
rules_version = '2';
service cloud.firestore {
  match /databases/{db}/documents {
    function activeMember(t) {
      return request.auth != null
        && request.auth.token.tenantId == t
        && exists(/databases/$(db)/documents/tenants/$(t)/members/$(request.auth.uid))
        && get(/databases/$(db)/documents/tenants/$(t)/members/$(request.auth.uid)).data.active == true;
    }
    match /tenants/{t}/{document=**} {
      allow read: if activeMember(t);
      allow write: if false;
    }
  }
}
```

- [ ] **Step 1: 失敗するテストを書く（バックエンド）。**

```python
def test_each_transition_publishes_summary_and_activity(world): ...
def test_summary_failure_does_not_block_pipeline(world):        # Review Focus 5
    world.summaries.fail = True
    world.upload(); world.redeliver_and_sweep_until_idle()
    assert world.order().status == "awaiting_approval"
    assert world.summaries.summaries == {}
    world.summaries.fail = False; world.sweep()
    assert world.summaries.summaries[(TENANT_A, world.order_id)].status == "awaiting_approval"
def test_summary_redelivery_is_idempotent(...): ...
```

  `dispatch_outbox` は、summary・activity の失敗で task の送信を止めないこと（kind ごとに独立して進める）をこのテストで確かめる。
- [ ] **Step 2: 失敗するテストを書く（ルール）。** `infra/firestore/rules.test.ts` を `@firebase/rules-unit-testing` と vitest で書く:
  - 自社の有効な利用者は `orderSummaries` を読める
  - 他社の利用者は読めない
  - クレームに `tenantId` がない利用者は読めない
  - `members` の文書がない利用者は読めない
  - `members.active == false` の利用者は、停止後に作られた新しい `orderSummaries` の文書も読めない
  - 誰も書けない
  - 購読中に停止したとき: `onSnapshot` を開いたあと `members.active=false` にし、その後に足した文書が届かない（またはエラーで購読が切れる）ことを確かめる。届いてしまう場合は、このテストを `it.fails` にせず、結果を報告に書いて止まる（設計書11章: 届く場合は画面側の購読を切る仕組みを段2の計画で足す）。
- [ ] **Step 3: 失敗を確かめる。** Run: `uv run pytest tests/test_summaries.py -q`、`cd infra/firestore && pnpm install && pnpm exec firebase emulators:exec --only firestore "pnpm exec vitest run"` / Expected: FAIL。
- [ ] **Step 4: 実装する。** `firebase.json` に `firestore.rules` と `indexes` のパス、エミュレータのポート（firestore 8080、auth 9099）、`hosting.public = "apps/web/dist"`、SPA の rewrite（`** → /index.html`）を書く。`infra/firestore/package.json` の devDependencies に `firebase-tools`・`@firebase/rules-unit-testing`・`vitest`・`firebase`。
- [ ] **Step 5: テストを通す。** ルート `Makefile` の `rules-check` を `cd infra/firestore && pnpm exec firebase emulators:exec --only firestore "pnpm exec vitest run"` にする。Run: `make check` / Expected: PASS。
- [ ] **Step 6: Commit**

```bash
git add services/backend infra/firestore firebase.json Makefile
git commit -m "feat: publish order summaries via outbox and enforce active-member Firestore rules"
```

---

### Task 12: Google Cloud と Firebase に置き、本物で通しを確かめる

このタスクは、GCP と Firebase のアカウントでの認証（`gcloud auth login`、`firebase login`）と、プロジェクトIDの決定が必要。**エージェントは Step 1 の前に止まり、ペアにプロジェクトID・請求先・リージョン（`asia-northeast1`）の確認と、ログインを頼む。**

**Files:**
- Create: `infra/deploy/README.md`, `infra/deploy/setup.sh`, `infra/deploy/deploy.sh`, `infra/deploy/smoke.sh`, `services/backend/Dockerfile`

**Interfaces:**
- Consumes: すべての前のタスク。
- Produces: 動いている `api`（認証あり）と `worker`（OIDC のみ）、Cloud Tasks のキュー `pipeline`（最大試行5回・判断）、Cloud Scheduler のジョブ `sweep`（毎分 `POST /internal/sweep`、OIDC）、Cloud SQL（PostgreSQL 17、`vector` 拡張、3つのDBユーザー）、Cloud Storage のバケット、Firebase（Auth のメール/パスワード、Firestore のルール、Hosting に `apps/web` の `fixture` 版）。

- [ ] **Step 1: `setup.sh` を書く（1回だけ実行するもの）。** API の有効化、サービスアカウント（`api-sa`、`worker-sa`、`tasks-invoker-sa`、`scheduler-sa`）と最小の権限、Cloud SQL のインスタンスと DB と3ユーザー（パスワードは Secret Manager）、`CREATE EXTENSION vector`、バケット、キュー、Firestore（ネイティブモード、`asia-northeast1`）、Identity Platform の有効化と**自分での登録の無効化**（`identitytoolkit` の `projects/{id}/config` の `client.permissions.disabledUserSignup=true`）。各コマンドは、すでにあるなら飛ばす形にする。
- [ ] **Step 2: `Dockerfile` と `deploy.sh` を書く。** 1つのイメージを `api`（`--allow-unauthenticated`。認証はアプリで行う）と `worker`（`--no-allow-unauthenticated`、`tasks-invoker-sa` と `scheduler-sa` にだけ `run.invoker`）の2サービスに、起動コマンドだけ変えて置く。デプロイの前に `juhacchu_migrator` で `alembic upgrade head` を実行する。Firestore のルールと Hosting を `firebase deploy --only firestore:rules,hosting` で置く。
- [ ] **Step 3: 架空の会社を作る。** Run: `uv run python -m juhacchu.tenants.cli create --name 大阪精機 --admin-email <ペアが指定するアドレス>` / Expected: 会社IDと、パスワード設定のメールの送信を表示。
- [ ] **Step 4: `smoke.sh` を書いて実行する。** admin でログインして ID トークンを取り（Firebase Auth の REST の `signInWithPassword`）、`tests/fixtures/order.pdf` を `POST /documents` し、Firestore の `orderSummaries/{orderId}` を最大2分ポーリングして `status == "awaiting_approval"` になるのを待つ。Expected: `OK awaiting_approval in <N>s`。
- [ ] **Step 5: 手で確かめる（停止の確認）。** worker の Cloud Run のリビジョンを、処理中に一度削除・再作成しても、`smoke.sh` の注文が最後まで進むことを確かめ、結果を `infra/deploy/README.md` の「確認の記録」に書く。
- [ ] **Step 6: Commit**

```bash
git add infra/deploy services/backend/Dockerfile
git commit -m "chore(infra): GCP/Firebase setup, deploy and smoke scripts"
```

---

## この計画が終わったら

- フロントのエージェントに `apps/web/docs/step-1/plan.md` から順に渡す（Task 4 の後ならいつでも始めてよい。Task 5 の生成型が要るのは step-1 の「データの入口」から）。
- 段2の計画（受付・読取の本物、承認・再計算・版番号、最終承認とまとめて承認、CSV出力の束）を書く。段2の計画には、API での会社の分離のテスト（会社Bの利用者で会社Aの注文・明細・原本の期限付きURL・CSV に触れない。設計書11章）を必ず入れる。この計画では注文の API がまだ 501 なので、分離は DB（Task 6）・利用者の操作（Task 7）・Firestore のルール（Task 11）で確かめている。
