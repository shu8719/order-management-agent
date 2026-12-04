# 受発注AI 段3（中身を入れる）実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 素通りだった照合係・在庫係・回答係を本物にし、品番マスタ・取引先・在庫を画面から見て直せるようにし、精度を測るためのダミー注文書を作れるようにする。照合で決めた品番・在庫の仮引当・回答納期・回答の下書きが確認画面と CSV に出るところまでを、手元と本番で動かす。

**Architecture:** 段2の作り（claim → トランザクションの外で処理 → 持ち主を確かめて書き込み、outbox、ポート）をそのまま使う。照合係は埋め込み（Vertex AI）とベクトル検索（pgvector、索引なし・会社で絞って全件と比べる）で品番を決める。在庫係は AI を呼ばず、書き込みのトランザクションの中で在庫の行をロックして仮引当をする（設計書7.4で、ここだけ行ロックを許している）。回答係は Gemini（Flash-Lite）で文面を下書きする。マスタと在庫は API と画面で直せるようにし、取り込み（CSV・Excel）は段5に残す。

**Tech Stack:** 段2と同じ。追加: `pgvector`（Python。SQLAlchemy の Vector 型）、`jpholiday`（日本の祝日）。Postgres の拡張 `vector`。

**Spec:** `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`（以下「設計書」）。特に 7.1（照合係・在庫係・回答係）、7.3（照合・異常・在庫の基準）、7.4（仮引当は1つの短いトランザクション）、8.1（products・inventory・allocations・inbound_schedules）、9章（マスタの API）、11.5（在庫の扱い）、14章の段3、17章（段0〜2の追記）。画面側の正本は `apps/web/docs/prd.md`・`apps/web/docs/spec/ui-spec.md`・`apps/web/docs/live.md`。持ち越し: `docs/backend/carry-over.md` の「段3で扱う」。

**この計画の範囲:** 設計書14章の段3（照合・在庫・回答・ダミー注文書）に、マスタ（品番・取引先・在庫）の API と画面の本物版、確認画面の候補の在庫数・「おすすめ」の印・入荷予定と仮引当、`carry-over.md` の「段3で扱う」のうち以下の作業に重なるものを足したもの。在庫の取り込み（CSV・Excel・写真）、別名の学習、メール受信、50枚での精度の評価は段4以降。

**ブランチ:** `feat/stage3`（main の 499c071 から）。

## Global Constraints

- 段2の Global Constraints はすべてそのまま有効（uv / pnpm のみ、`make -C services/backend check`、契約を変えたら `make contract-check` と `cd apps/web && pnpm check && pnpm test`、会社IDはパラメータで受け取らない、新しい業務テーブルは ENABLE+FORCE RLS・0001 と同じポリシー・会社IDを含む複合外部キー、AI・Storage・Firestore・Cloud Tasks の I/O の間にトランザクションを握らない、送信は outbox、テストで本物の Gemini・Firebase・GCP を呼ばない、人の操作は版番号付きで違えば 409、確定は人の最終承認だけ、画面の文は日本語で「FAX」を出さない、止まった理由は係の言葉で1つ2文まで、秘密を出さない、Co-Authored-By の行）。
- 埋め込みは `gemini-embedding-001`、`output_dimensionality=768`、列は `vector(768)`（判断。モデル ID と次元は Task 9 で本物を呼んで確かめる）。ベクトルの索引（HNSW 等）は作らない。会社で絞ってから全件と cosine 距離を比べる（設計書8.1）。
- 埋め込みの呼び出しはトランザクションの外。結果の保存は短いトランザクション。
- 仮引当は、書き込みのトランザクションの中で、対象の品番の `inventory` の行を `FOR UPDATE` でロックしてから行う。引当できる数（`on_hand` − `cleared_at IS NULL` の仮引当の合計）がマイナスにならないことを、そのトランザクションの中で確かめる（設計書7.4）。仮引当の合計を別の列に二重に持たない（設計書8.1）。
- 営業日は土日と日本の祝日（`jpholiday`）を除く。会社ごとの休業日は扱わない（設計書11.5）。日付は日本時間。
- 拡張 `vector` は、マイグレーションではなく、DB を用意する側（`infra/deploy/bootstrap_db.py`・テストの fixture・`scripts/dev.py`）が特権ユーザーで `CREATE EXTENSION IF NOT EXISTS vector` を実行する。マイグレーションは拡張があることを前提にする（判断。`juhacchu_migrator` は拡張を作る権限を持たないため）。

## Review Focus

1. **同じ在庫品を2つの注文が同時に引き当てる** → 2つの合計が在庫数を超えない。後の注文は足りなければ確認待ちになる。→ Task 4 のテスト `test_concurrent_allocations_never_overdraw`。
2. **仮引当のある注文を差し戻す・再計算する** → その注文の仮引当が1回だけ戻り、ほかの注文が引き当てられる数が増える。再計算では在庫係で引き当て直す。→ Task 4 のテスト `test_reject_releases_allocations`・`test_recompute_releases_then_reallocates`。
3. **人が品番を選んだあと、取引先を直して照合からやり直す** → 人が選んだ品番は照合係に上書きされない。→ Task 3 のテスト `test_matching_keeps_human_chosen_product`。
4. **在庫を管理しない会社・在庫の行が無い在庫品** → 落ちずに「在庫情報なし」で確認待ちになり、回答納期は人が決める。→ Task 4 のテスト `test_no_inventory_info_needs_review`。
5. **品番マスタが空の会社・埋め込みの API が落ちる** → マスタが空なら全明細が理由付きの確認待ち。API の失敗は再試行され、最後は理由付きの `failed`。→ Task 3 のテスト `test_matching_with_empty_master_needs_review`・`test_embedding_failure_retries_then_fails`。

---

## ファイル構成（この計画で作る・変えるもの）

```
juhacchu-ai/
├── data/samples/                         マスタの見本を広げる（取引先5・品番20・在庫・入荷予定）（Task 1）
├── data/dummy/                           ダミー注文書の生成（Task 8）
├── services/backend/
│   ├── migrations/versions/0005_stage3.py
│   └── src/juhacchu/
│       ├── db/models.py                  Inventory・Allocation・InboundSchedule、products.embedding、order_lines.product_locked
│       ├── tenants/masters.py            在庫・入荷予定の CSV も取り込む（Task 1）
│       ├── masters/service.py            マスタと在庫の読み書き（Task 2）
│       ├── llm/port.py                   Llm.embed（Task 3）
│       ├── pipeline/normalize.py         品番・品名の正規化（Task 3）
│       ├── pipeline/matching.py          照合係（Task 3）
│       ├── pipeline/allocation.py        在庫係（Task 4）
│       ├── pipeline/business_days.py     営業日（Task 4）
│       ├── pipeline/reply.py             回答係（Task 5）
│       ├── pipeline/runner.py            persist が止まる理由を返せるようにする（Task 4）
│       ├── orders/actions.py             差し戻し・再計算で仮引当を戻す、人が選んだ品番を固定（Task 3・4）
│       └── orders/query.py               候補の在庫数・おすすめ・入荷予定・仮引当（Task 6）
└── apps/web/                             マスタ・在庫と確認画面の本物版（Task 7）
```

---

### Task 1: 段3のテーブルと、見本のマスタ・在庫

**Files:**
- Create: `services/backend/migrations/versions/0005_stage3.py`
- Modify: `services/backend/src/juhacchu/db/models.py`、`tests/conftest.py`（拡張を作る）、`scripts/dev.py`（同）、`infra/deploy/bootstrap_db.py`（同）、`pyproject.toml`（`pgvector`）
- Modify: `src/juhacchu/tenants/masters.py`・`tenants/cli.py`（在庫・入荷予定の CSV）、`src/juhacchu/tenants/dev_seed.py`
- Modify: `data/samples/customers.csv`・`products.csv`、Create: `data/samples/inventory.csv`・`inbound.csv`、`data/samples/README.md`
- Test: `tests/test_rls.py`、`tests/test_masters_cli.py`、`tests/test_dev_seed.py`

**Interfaces:**
- Produces（テーブル。0001〜0004 と同じ書き方）:
  - `products` に `embedding vector(768) NULL`、`embedded_text text NULL`（埋め込みを作った元の文。変わったら作り直す印）
  - `order_lines` に `product_locked boolean NOT NULL DEFAULT false`（人が品番を決めた。照合係は上書きしない）
  - `inventory`: tenant_id, product_id, on_hand int NOT NULL CHECK (on_hand >= 0), as_of timestamptz NOT NULL。PRIMARY KEY (tenant_id, product_id)、複合外部キーで products へ
  - `allocations`: id, tenant_id, order_id, order_line_id, product_id, quantity int NOT NULL CHECK (quantity > 0), created_at, cleared_at NULL。複合外部キーで orders・order_lines・products へ。部分索引 `(tenant_id, product_id) WHERE cleared_at IS NULL`
  - `inbound_schedules`: id, tenant_id, product_id, date, quantity int NOT NULL CHECK (quantity > 0)。索引 `(tenant_id, product_id, date)`
  - `juhacchu_app` に与える権限は SELECT / INSERT / UPDATE だけ（DELETE なし。仮引当は `cleared_at` で戻す）
- Produces: `load-masters` が `--inventory inventory.csv`（`code,on_hand,as_of`）と `--inbound inbound.csv`（`code,date,quantity`）も受ける。品番は code で引く。入荷予定はその会社の分を入れ直す（同じ (code, date) は数量を上書き）。今までどおり全行を先に確かめ、誤りがあれば何も書かない。
- Produces: 見本のマスタを、取引先5社・品番20件（在庫品14・受注生産品6）・在庫14件・入荷予定5件に広げる（すべて架空。今の `C001`〜`C003`・`P-1001` などは残す。`order-sample-01.pdf` の明細は引き続き照合できること）。`seed_dev` も同じデータを入れる。

- [ ] **Step 1: 失敗するテストを書く**: `test_rls.py` に新しい3テーブルの FORCE RLS・他社の行が見えない・他社を指す複合外部キーの拒否・DELETE の権限が無いこと、`products.embedding` が `vector(768)` であること。`test_masters_cli.py` に在庫・入荷予定の取り込み（知らない code・負の数・日付の誤りは行番号付きの誤りで何も書かない、入荷予定は入れ直し）。`test_dev_seed.py` に在庫と入荷予定が入ること。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。拡張は conftest・dev.py・bootstrap_db.py が特権ユーザーで作る（Global Constraints）。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): add stage-3 tables, pgvector, and sample inventory`

---

### Task 2: 品番・取引先・在庫の API

**Files:**
- Create: `src/juhacchu/masters/service.py`
- Modify: `src/juhacchu/api/app.py`、`contract/api_schemas.py`
- Test: `tests/test_masters_api.py`

**Interfaces:**
- Produces（契約の変更）: `InventoryItemOut` に `provisional: int`（その品番の有効な仮引当の合計）、`incoming: list[IncomingOut]`（`IncomingOut {date, quantity}`、今日以降、日付の順）。`as_of` は日付ではなく日時（`datetime`）にする。`InventoryEdit {product_id, on_hand, as_of: datetime | None}`。
- Produces（API）:
  - `GET /products`・`GET /customers`（viewer。段2のまま）
  - `PUT /products`・`PUT /customers`（admin）: 送られた一覧を code で入れるか更新する（送られなかった行は消さない。DELETE の権限を持たないため・判断）。code の重複・空・知らない kind・負の単価は 422（行の位置付き）。品番の code か name が変わったら `embedding` と `embedded_text` を空にする（照合係が作り直す）。応答は保存後の全件。
  - `GET /inventory`（viewer）: その会社の全品番について、在庫の行が無ければ載せない。`provisional` と `incoming` を付ける。
  - `PUT /inventory`（admin）: `list[InventoryEdit]`。`on_hand` < 0 は 422。`as_of` が無ければ今。応答は `GET /inventory` と同じ。
- 段2の `PUT` の 501 は無くなる。画面の「この機能はまだ使えません」の出どころは Task 7 で片付ける。

- [ ] **Step 1: 失敗するテストを書く**: `test_put_products_upserts_by_code_and_keeps_missing`、`test_put_products_rejects_duplicates_and_bad_kind`、`test_renaming_a_product_clears_its_embedding`、`test_inventory_lists_provisional_and_future_incoming`、`test_put_inventory_rejects_negative`、`test_viewer_cannot_put_masters`（403）、`test_masters_isolated_per_tenant`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): product, customer and inventory APIs`

---

### Task 3: 埋め込みと照合係

**Files:**
- Modify: `src/juhacchu/llm/port.py`・`llm/vertex.py`・`llm/canned.py`・`testing/fakes.py`、`settings.py`
- Create: `src/juhacchu/pipeline/normalize.py`、`pipeline/matching.py`
- Modify: `src/juhacchu/pipeline/build.py`、`orders/edits.py` または `orders/actions.py`（人が品番を決めたら `product_locked = true`）
- Test: `tests/test_normalize.py`、`tests/test_matching.py`、`tests/test_llm.py`

**Interfaces:**
- Produces: `Llm.embed(*, model: str, texts: Sequence[str], task: Literal["document", "query"], timeout_seconds: int | None = None) -> EmbedResult`（`EmbedResult {vectors: list[list[float]], model: str, input_tokens: int}`）。`VertexLlm` は `embed_content` に `output_dimensionality=768` と task type（`RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY`）を渡す。`CannedLlm` は文字列から決まる 768 次元のベクトル（同じ文なら同じ・正規化済み）を返す。`ScriptedLlm` は台本のベクトルを返す。
- Produces: `Settings.embedding_model = "gemini-embedding-001"`。
- Produces: `normalize_code(s) -> str`（NFKC、英字は大文字、空白を除き、ハイフンの仲間（‐ - ‒ – — ― − ｰ ー）を `-` にそろえる）、`normalize_name(s) -> str`（NFKC、空白を1つにまとめて前後を除き、英字は大文字）。
- Produces: `matching_handler(deps, llm) -> StageHandler`:
  1. 埋め込みの無い（または `embedded_text` が今の「code name」と違う）品番を、その会社の分だけ最大100件まで埋め込み、短いトランザクションで保存する（トランザクションの外で呼ぶ。冪等）。
  2. 明細ごとに: `product_locked` なら何もしない。読み取った品番を正規化して code が一致すれば決定。次に品名を正規化して name が一致すれば決定。どちらも無ければ「読み取った品番 品名」を `query` で埋め込み、その会社の品番と cosine 類似度を比べ、上位3件を候補にする。1位の類似度が `review_criteria.match_similarity_min` 以上で、かつ2位との差が `MATCH_MARGIN_MIN = 0.05`（判断。段4で評価データから決め直す）以上なら決定。
  3. `persist` は明細の `product_id` と `match_candidates`（`[{product_id, code, name, score}]`、上位3件）を書く。
- 止まる理由（`review_reasons`）:
  - 決めきれない: `{N}行目の品番を決めきれませんでした。候補から選んでください。`
  - 品番マスタが空: `品番マスタに品目がありません。品番マスタを登録してください。`（1つだけ）
  - 数量の異常: その取引先・品番の過去の確定した明細の数量の平均の `review_criteria.quantity_ratio_max` 倍以上（過去が1件以上あるときだけ）: `{N}行目の数量が、この取引先のいつもの量（平均 {avg}）より大きく外れています。確かめてください。`
  - 単価の違い: 注文書の単価と品番マスタの単価が両方あって違う: `{N}行目の単価が品番マスタ（{master}円）と違います。確かめてください。`
- 人が承認で品番を選んだ・変えた明細は `product_locked = true` にする（取引先を直して照合からやり直しても上書きしない）。

- [ ] **Step 1: 失敗するテストを書く**: `test_normalize.py`（全角・ハイフンの仲間・空白）。`test_matching.py`: `test_exact_code_match_decides`、`test_normalized_name_match_decides`、`test_vector_match_decides_when_clear`、`test_close_candidates_need_review`（理由の文と候補3件）、`test_matching_keeps_human_chosen_product`、`test_matching_with_empty_master_needs_review`、`test_quantity_far_above_average_needs_review`、`test_unit_price_differs_from_master_needs_review`、`test_missing_embeddings_are_created_once`（2回配信で埋め込みの呼び出しは1回分）、`test_embedding_failure_retries_then_fails`、`test_other_tenant_products_never_candidates`。`test_llm.py` に embed の応答の読み方と次元の検査。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): matching clerk with normalisation and vector search`

---

### Task 4: 在庫係と仮引当

**Files:**
- Create: `src/juhacchu/pipeline/allocation.py`、`pipeline/business_days.py`
- Modify: `src/juhacchu/pipeline/handlers.py`・`pipeline/runner.py`（persist が止まる理由を返せる）、`pipeline/build.py`、`orders/actions.py`（差し戻し・再計算で仮引当を戻す）、`pyproject.toml`（`jpholiday`）
- Test: `tests/test_business_days.py`、`tests/test_allocation.py`、`tests/test_order_actions.py`

**Interfaces:**
- Produces: `add_business_days(start: date, days: int) -> date`（土日と祝日を除く。`days = 0` は start そのもの、start が休みなら次の営業日）。
- Produces（runner）: `persist` の型を `Callable[[Session, Order], list[str] | None]` にし、返した理由を `StageResult.review_reasons` に足してから状態を決める（判断。仮引当はロックの中でしか決まらないため）。既存の persist は None を返す。
- Produces: `allocation_handler(deps) -> StageHandler`（AI を呼ばない。handler 自体は何も読まず、すべて persist の中で行う）。persist の中で:
  1. この注文の有効な仮引当をすべて戻す（`cleared_at = now`。冪等にするため）。
  2. 会社の設定 `manage_inventory` が false なら、在庫品の明細ごとに `{N}行目は在庫情報がありません。回答納期を決めてください。` を理由にし、引き当てない。
  3. 明細ごとに（行番号の順。デッドロックを避けるため、ロックは品番IDの順にまとめて取る）:
     - 品番が無い: `{N}行目の品番が決まっていません。品番を選んでください。`
     - 数量が無い: 何もしない（読取の理由で止まっているはず）。
     - 在庫品: `inventory` の行が無ければ「在庫情報がありません」の理由。あれば `on_hand − 有効な仮引当の合計` が数量以上なら `allocations` に1行入れ、`reply_date` を、人が入れた回答納期があればそれ、なければ希望納期、それも無ければ受信日の翌営業日にする。足りなければ引き当てず `{N}行目の{品名}は在庫が足りません（必要 {q}、引当できる数 {a}）。回答納期を決めてください。`
     - 受注生産品: 受信日（日本時間）に `lead_time_days` 営業日を足した日を `reply_date` の案にする（人が入れた回答納期があればそれを優先）。希望納期より後なら `{N}行目は製作日数を足すと希望納期に間に合いません（最短 {date}）。回答納期を決めてください。`。`lead_time_days` が無ければ「製作日数が品番マスタにありません」で止める。
- Produces（actions）: 差し戻しでその注文の有効な仮引当を戻す。再計算（`allocation` かそれより前からやり直す）でも、やり直しの前に戻す（設計書7.2 規則5）。どちらも同じトランザクションで。
- `OrderLineOut.allocated_quantity` は、その明細の有効な仮引当の数量（無ければ null）。

- [ ] **Step 1: 失敗するテストを書く**: `test_business_days.py`（週末・祝日・年末年始の例）。`test_allocation.py`: `test_stock_item_allocates_when_enough`、`test_stock_shortage_needs_review_without_allocating`、`test_make_to_order_proposes_date_by_business_days`、`test_make_to_order_too_late_needs_review`、`test_no_inventory_info_needs_review`（設定 false と、行の無い品番の両方）、`test_concurrent_allocations_never_overdraw`（2つの注文を別スレッドで同時に書き込み。合計が在庫数以下、片方は確認待ち）、`test_rerun_does_not_double_allocate`、`test_human_reply_date_is_kept`。`test_order_actions.py` に `test_reject_releases_allocations`、`test_recompute_releases_then_reallocates`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): allocation clerk with row-locked provisional allocations`

---

### Task 5: 回答係

**Files:**
- Create: `src/juhacchu/pipeline/reply.py`
- Modify: `src/juhacchu/pipeline/build.py`、`llm/canned.py`、`settings.py`
- Test: `tests/test_reply.py`

**Interfaces:**
- Produces: `Settings.reply_model = "gemini-3.1-flash-lite"`。
- Produces: `ReplyOutput(BaseModel) {subject: str, body: str}`。`reply_handler(deps, llm) -> StageHandler`: 会社名、取引先名、注文番号、明細（品番・品名・数量・単位・回答納期、在庫が足りない・回答納期が未定の行はその旨）をプロンプトに入れ、受注確認と納期回答の文面（日本語のビジネス文書、宛名・本文・結び）を下書きする。`persist` は `reply_drafts` に入れるか更新する（`body` は「件名: …」の1行目と本文）。止まる理由は出さない。`llm_timeout_seconds(Stage.reply)` を渡す。プロンプトの版を `stage_runs.input` に残す。
- 文面の中に、注文書に無い値（金額の合計・納期）を作らせない指示をプロンプトに入れる。回答納期が未定の行は「追ってご連絡します」とする。
- `CannedLlm` に決まった文面を足す（手元用）。

- [ ] **Step 1: 失敗するテストを書く**: `test_reply_draft_is_saved`、`test_reply_rerun_updates_the_same_draft`、`test_prompt_marks_undecided_reply_dates`、`test_reply_llm_failure_retries_then_fails`、`test_reply_draft_in_order_detail`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): reply clerk drafts confirmation letters`

---

### Task 6: 確認画面の候補・在庫の情報（契約）

**Files:**
- Modify: `src/juhacchu/orders/query.py`、`contract/api_schemas.py`
- Test: `tests/test_orders_read.py`

**Interfaces:**
- Produces（契約の変更）:
  - `MatchCandidate` に `on_hand: int | None`（在庫の行が無ければ null）、`recommended: bool`（候補の1位。決まっていない明細だけ true になりうる）
  - `OrderLineOut` に `stock: LineStockOut | None`（在庫品で品番があるとき。`{on_hand, as_of, provisional_others, incoming: list[IncomingOut]}`。`provisional_others` はこの注文以外の有効な仮引当の合計）
- `GET /orders/{id}` が上を埋める。読み出しは1回の問い合わせの組で、明細の数に比例して問い合わせが増えないこと。

- [ ] **Step 1: 失敗するテストを書く**: `test_candidates_have_stock_and_recommendation`、`test_line_stock_excludes_own_allocation`、`test_incoming_only_future_and_sorted`、`test_make_to_order_line_has_no_stock`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): stock, incoming and recommendation on review candidates`

---

### Task 7: 画面の本物版（マスタ・在庫・確認画面）

`apps/web/AGENTS.md` の決まり（TDD、検査、ステップの終わりの報告）に従う。

**Files:**
- Modify: `apps/web/src/app/shared/data/live-data-source.ts`、`data-source.ts`、マスタ・在庫の画面（`apps/web/src/app/master/`）、確認画面（`apps/web/src/app/order-review/`）、`apps/web/docs/live.md`・`docs/spec/ui-spec.md`
- Test: 各 `*.test.ts(x)`、E2E は架空データ版のまま

**Interfaces:**
- Consumes: Task 2・5・6 の API と生成型。
- Produces:
  - 品番マスタ・在庫: 本物版で `GET /products`・`GET /inventory` から一覧（仮引当数・入荷予定を含む）を出し、admin は品番・取引先・在庫数を直して `PUT` で保存できる。「この機能はまだ使えません」は在庫の取り込み（段5）にだけ残す。
  - 確認画面: `candidateExtras` を `MatchCandidate.on_hand`・`recommended` から、`incoming` を `OrderLineOut.stock` から作る（架空データ版だけが持っていた値を、本物版でも出す）。回答の下書きを出す。
  - 取引先コードの重複の確かめを backend と同じ規則（大文字小文字を区別する、前後の空白を除く）にそろえる。
  - `carry-over.md` の画面の持ち越し: CSV のダウンロードの失敗と在庫の読み込みの失敗を、日本語の文で出す（処理されない Promise の拒否にしない）。空の `role="status"` の要素が flex の間隔を増やさないようにする。
  - `docs/live.md` の「contract にまだ無いもの」を更新する。

- [ ] **Step 1: 失敗するテストを書く**: `live-data-source.test.ts` に「在庫の一覧が仮引当と入荷予定を持つ」「候補の在庫数とおすすめを OrderDetail から読む」「PUT /products の 422 を行の誤りとして返す」。マスタ画面と確認画面のテストに本物版の表示。
- [ ] **Step 2:** `pnpm test` で失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: 手で確かめる:** 手元（`scripts/dev.py`、`JUHACCHU_LLM=canned`、`pnpm dev:local`）で、`suzuki@example.com`（admin）で在庫数を直す → `sato@example.com` で見本の注文書をアップロード → 照合・在庫・回答を経て最終承認待ち → 確認画面で候補の在庫数・仮引当・回答の下書きが見える → 承認 → CSV。画面の写しを `apps/web/docs/live/` に足す。自分が起動したものだけを最後に止める。
- [ ] **Step 6: Commit** `feat(web): live masters, inventory and review stock details`

---

### Task 8: ダミー注文書の生成

**Files:**
- Create: `data/dummy/generate.py`、`data/dummy/templates.py`、`data/dummy/README.md`
- Create: `services/backend/tests/test_dummy_generator.py`（生成物の形だけを確かめる）

**Interfaces:**
- Produces: `uv run --project services/backend python data/dummy/generate.py --font <ttf/ttc> --count N --seed S --out <dir>` … 見本のマスタ（`data/samples/*.csv`）から、架空の注文書の PDF と正解の JSON を N 組作る。同じ seed なら同じ物ができる。
  - 書式は3種類以上（表の罫線あり・罫線なし・明細が右寄せの縦長など）。1〜3ページ、明細1〜12行。
  - ゆらぎ: 傾き（±0〜4°）、かすれとノイズ、解像度（150〜300dpi）、品番の欄が空の行、品名の表記ゆれ（全角・半角、略称、型番の区切り）、手書き風の数量（別の書体を指定できれば）、年の無い日付。
  - 正解の JSON（1枚ごと）: `{"file", "customer_code", "order_number", "requested_date", "lines": [{"line_no", "product_code", "raw_name", "quantity", "unit", "unit_price"}], "variations": [...]}`。段4の評価スクリプトがこれと抽出結果を比べる。
  - 実在の会社名・人名・住所・電話番号は使わない（電話は 0000 を含む番号、メールは `.example.com`）。
- 生成物そのものは commit しない（`data/dummy/out/` を .gitignore）。見本として3枚だけ `data/dummy/examples/` に置く。
- README に、班のリサーチ担当が書式を足すときの手順（`templates.py` に関数を1つ足す）を書く。

- [ ] **Step 1: 失敗するテストを書く**: `test_same_seed_same_output`（正解の JSON が同じ）、`test_truth_matches_masters`（正解の品番・取引先がすべて見本のマスタにある）、`test_page_and_line_counts_in_range`、`test_no_real_contact_info`（電話・メールの形）。PDF の描画はテストではフォントの代わりに Pillow の既定の書体で行う（日本語は描けなくてよい。形だけを見る）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。手元で `--count 5` を作り、1枚を目で確かめる（写しを報告に書く）。
- [ ] **Step 5: Commit** `feat(data): dummy order generator with ground truth for evaluation`

---

### Task 9: 本番に出し、本物の照合・在庫・回答で通しを確かめる

**この作業の前に、人に確認してから始める**（クラウドの変更・費用）。

**Files:**
- Modify: `infra/deploy/setup.sh`・`bootstrap_db.py`（拡張 `vector`）、`deploy.sh`（新しい設定）、`smoke.sh`、`infra/deploy/check_models.py`（埋め込みも確かめる）、`README.md`
- Modify: 設計書17章（追記）

- [ ] **Step 1: モデルを確かめる:** `check_models.py` で `gemini-embedding-001`（768 次元）と `reply_model` を1回ずつ呼ぶ。通らなければ代わりを試し、通った値を `Settings` の既定と設計書17章に書く。
- [ ] **Step 2:** Cloud SQL に特権ユーザー（postgres）で `CREATE EXTENSION IF NOT EXISTS vector` を実行し（`bootstrap_db.py` に足す）、`juhacchu_migrator` でマイグレーション 0005 を流す。
- [ ] **Step 3:** api・worker・画面を出し直す。見本の会社に、広げた見本のマスタ・在庫・入荷予定を `load_masters.sh` で入れる。
- [ ] **Step 4: 通しを確かめる**（`smoke.sh` を広げる）: ダミー注文書を1枚（新しい内容で、二重取り込みにならないもの）アップロード → 照合・在庫・回答を経て最終承認待ちか理由付きの確認待ち → 確認待ちなら版番号付きで承認して再開 → 最終承認 → CSV。品番が決まった行数、仮引当の数、回答の下書きがあること、`stage_runs` の各段階のモデルとトークン数を報告に書く。
- [ ] **Step 5:** 設計書17章に「段3の実装で決めたこと」を足す（埋め込みのモデルと次元、照合の決め方と `MATCH_MARGIN_MIN`、persist が理由を返す、仮引当のロックの順、営業日、回答の下書きの決まり、マスタの PUT は消さない、拡張を作る場所、ダミー注文書の形）。
- [ ] **Step 6: Commit** `chore(infra): deploy stage 3 with pgvector and the matching, allocation and reply clerks`
