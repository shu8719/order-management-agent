# 受発注AI 段5（広げる）— 在庫の取り込みと読み誤りへの守り 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 各社の在庫表（CSV・Excel）を取り込み、今の在庫との差分を人が確かめて直してから反映できるようにする。反映のときに「この在庫表に反映済みの CSV 出力」を選ぶと、その出力に含まれる注文の仮引当だけが片付く（設計書11.5）。あわせて、段4の評価で見つかった「確信度の高い読み誤り」が人に気づかれないまま進む道を減らす守り（注文番号の形と重複、単価の列の読み落とし、承認で単位を直したときの照合のやり直し）を足す。

**Architecture:** 取り込みは api の短い処理で行う。ファイルを受け取って中身で形式を確かめ、原本を Cloud Storage に置き（トランザクションの外）、会社の設定の「列の対応」で読み、今の在庫と比べた下書き（`inventory_imports`、状態 `draft`）を1つのトランザクションで保存する。反映は1つのトランザクションで、下書きの行をロックして状態を確かめ、在庫の行を品番IDの順にロックして（在庫係と同じ順）在庫数を書き、選ばれた CSV 出力の注文の仮引当を片付け、出力に「反映済み」の印を付ける。読み誤りへの守りは、読取係・照合係の止まる理由に足す（その取引先の確定した注文を手がかりにする。手がかりが無ければ何もしない）。

**Tech Stack:** 段4と同じ。追加: `openpyxl`（Excel の .xlsx を読む）。

**Spec:** `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`（以下「設計書」）。特に 3章のゴール6、8.1（`inventory_imports`・`exports`・`allocations`）、9章（`POST /inventory/imports`・`GET /inventory/imports/{id}`・`POST /inventory/imports/{id}/apply`）、10.5・10.6、11.5（在庫の扱い）、17章（段0〜4の追記。特に段4の「残った課題」）。画面側の正本は `apps/web/docs/prd.md`・`apps/web/docs/spec/ui-spec.md`（3.5 品番マスタ・在庫）。持ち越し: `docs/backend/carry-over.md` の「段4の評価で見つかり、段5以降に持ち越すもの」。

**この計画の範囲:** 設計書14章の段5のうち、在庫の取り込み（CSV・Excel）と、段4から持ち越した読み誤りへの守り。チャレンジ目標（別名の学習・メール受信・ローカルLLMの比較・写真の在庫取り込み）は含めない（相談して別の計画にする）。本番前の強化（`carry-over.md` の「本番前」）も含めない。

**ブランチ:** `feat/stage5`（main の b2548c8 から）。

## Global Constraints

- 段4までの Global Constraints はすべてそのまま有効（uv / pnpm のみ、`make -C services/backend check`、契約を変えたら `make contract-check` と画面の検査、会社IDはパラメータで受け取らない、新しいテーブルは ENABLE+FORCE RLS・0001 と同じポリシー・会社IDを含む複合外部キー、`juhacchu_app` には SELECT/INSERT/UPDATE だけ、AI・Storage・Firestore・Cloud Tasks の I/O の間にトランザクションを握らない、テストで本物の Gemini・GCP を呼ばない、架空のデータだけ、秘密を出さない、Co-Authored-By の行）。
- 在庫の取り込みは、**反映するまで在庫数も仮引当も変えない**（設計書11.5・ui-spec 3.5）。
- 反映のロックの順は、在庫係（`pipeline/allocation.py`）と同じ「取り込みの行 → 在庫の行を品番IDの順」。在庫係と同時に動いても行き詰まらないこと。
- 仮引当を片付けるのは、**選ばれた CSV 出力に含まれる注文の仮引当だけ**。選ばれなかった出力の注文と、まだ出力していない注文の仮引当は残す（設計書11.5）。CSV を出力しただけでは片付けない。
- 取り込むファイルは、形式を拡張子ではなく中身で確かめる。大きさは 5MB・2万行まで（判断）。古い Excel（.xls）は断る（理由のコードを返す）。読めない行は 500 にせず「読み取れなかった行」に入れる。
- 読み誤りへの守りは、手がかり（その取引先の確定した注文）が足りないときは何もしない（新しい取引先で誤った止め方をしない）。止まる理由は係の言葉で1つ2文まで。
- 本番の DB の移行とデプロイの前には、人に確認する（Task 7）。

## Review Focus

1. **同じ下書きを2人の管理者がほぼ同時に反映する** → 1回だけ反映され、もう1人は 409。在庫数も仮引当も2回変わらない。→ Task 3 のテスト `test_concurrent_apply_applies_once`。
2. **反映と在庫係が同時に動く** → 行き詰まらず、反映後の在庫数と仮引当の合計がつじつまの合う値になる。→ Task 3 のテスト `test_apply_and_allocation_run_concurrently`。
3. **選んだ CSV 出力の注文だけ仮引当が片付く** → 選ばなかった出力の注文・まだ出力していない注文・差し戻した注文の仮引当は変わらない。→ Task 3 のテスト `test_only_selected_exports_release_allocations`。
4. **Shift_JIS の CSV・全角の数字・「1,200」・空の行・結合した見出しの Excel** → 読めるものは読み、読めないものは行番号付きで「読み取れなかった行」に入る。500 にならない。→ Task 1 のテスト `test_messy_sheets_never_crash`。
5. **注文番号の守りで、確定した注文が無い（または少ない）取引先** → 何も言わない（誤って止めない）。→ Task 5 のテスト `test_order_number_guard_needs_history`。

---

## ファイル構成（この計画で作る・変えるもの）

```
juhacchu-ai/
├── data/samples/inventory-sheets/            取り込みの見本（CSV・Excel。架空）（Task 1）
├── services/backend/
│   ├── migrations/versions/0008_inventory_imports.py
│   └── src/juhacchu/
│       ├── inventory/parse.py                在庫表の読み取り（CSV・Excel・列の対応）（Task 1）
│       ├── inventory/imports.py              下書きの作成・反映・取り消し（Task 2・3）
│       ├── api/app.py                        取り込みの API（Task 2・3）
│       ├── tenants/settings.py               列の対応の確かめ（Task 2）
│       ├── pipeline/guards.py                読み誤りへの守り（Task 5）
│       ├── pipeline/extraction.py・matching.py   守りを止まる理由に足す（Task 5）
│       └── orders/edits.py                   単位の修正で照合からやり直す（Task 5）
├── apps/web/                                 取り込みの画面・列の対応の設定・候補の見え方（Task 4・5）
└── data/eval/guards.py                       守りの効き目を記録した結果で試算する（Task 6）
```

---

### Task 1: 取り込みのテーブルと、在庫表の読み取り

**Files:**
- Create: `services/backend/migrations/versions/0008_inventory_imports.py`
- Modify: `services/backend/src/juhacchu/db/models.py`、`pyproject.toml`（`openpyxl`）
- Create: `services/backend/src/juhacchu/inventory/__init__.py`・`inventory/parse.py`
- Create: `data/samples/inventory-sheets/`（`make_sheets.py` と、作った見本: Shift_JIS の CSV・UTF-8 の CSV・Excel・崩れた Excel）
- Test: `tests/test_rls.py`、`tests/test_inventory_parse.py`

**Interfaces:**
- Produces（テーブル）: `inventory_imports`: id, tenant_id, file_name, content_type, storage_path, status（`draft`/`applied`/`discarded` の CHECK）, version int（既定 1）, as_of timestamptz NULL, rows jsonb（差分の行）, unreadable_rows jsonb, unknown_codes jsonb, reflected_export_ids jsonb（反映のときに選ばれた出力）, created_by, created_at, applied_by NULL, applied_at NULL。`exports.reflected_in_import_id` に `inventory_imports` への複合外部キーを足す（段3から持ち越し）。RLS・権限は 0001〜0007 と同じ（DELETE なし）。
- Produces: `parse_inventory_file(data: bytes, file_name: str, column_map: ColumnMap) -> ParsedSheet`
  - `ColumnMap`: `code`（品番の列の見出し）、`quantity`（在庫数の列の見出し）、任意で `sheet`（Excel のシート名。無ければ最初のシート）と `header_row`（見出しの行番号。無ければ上から20行の中で両方の見出しがそろう最初の行）。空の対応なら、見出しの候補（品番: 「品番」「品目コード」「コード」「code」、在庫数: 「在庫数」「在庫」「現在庫」「数量」「qty」）から探す。
  - 形式: 中身で判定する。Excel は .xlsx（zip の先頭）だけ。CSV は UTF-8（BOM あり・なし）か Shift_JIS（cp932）を判定し、区切りはカンマかタブ。
  - 数の読み方: 全角の数字・桁区切りの「,」・前後の空白・末尾の単位の文字（「1,200個」）を許す。小数・負の数・数でないものは「読み取れなかった行」。品番は NFKC と前後の空白を除いて照合係と同じ正規化（`normalize_code`）で比べる。
  - `ParsedSheet`: `rows: list[(row_no, code, quantity)]`、`unreadable: list[(row_no, raw)]`、`header_row: int`、`sheet: str | None`。同じ品番が2回出たら、後の行を「読み取れなかった行」に入れる（理由付き）。
  - 断る理由のコード（`ParseRejected`）: `unsupported_type`（.xls を含む）、`too_large`（5MB）、`too_many_rows`（2万行）、`no_header`（見出しが見つからない）、`empty`。
- 見本の在庫表（`data/samples/inventory-sheets/`）は、`data/samples/products.csv` の在庫品の一部を、今の在庫数と少し変えた数で載せる（架空）。崩れた見本には、空の行・結合した見出し・全角の数字・「1,200個」・負の数・マスタにない品番を入れる。

- [ ] **Step 1: 失敗するテストを書く**: `test_rls.py` に `inventory_imports` の FORCE RLS・他社の行が見えない・DELETE の権限が無い・`exports.reflected_in_import_id` の複合外部キー。`test_inventory_parse.py` に `test_reads_sjis_csv_with_map`、`test_reads_utf8_bom_tab_separated`、`test_reads_xlsx_named_sheet_and_header_row`、`test_finds_header_without_map`、`test_messy_sheets_never_crash`（崩れた見本で例外を出さず、行番号付きで読み取れなかった行に入る）、`test_quantity_formats`（全角・「1,200」・「1,200個」は読める、小数・負は読めない）、`test_duplicate_code_goes_to_unreadable`、`test_rejects_xls_and_oversize`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(backend): inventory import table and sheet parsing for CSV and Excel`

---

### Task 2: 取り込みの下書きの API と、列の対応の設定

**Files:**
- Create: `services/backend/src/juhacchu/inventory/imports.py`
- Modify: `services/backend/src/juhacchu/api/app.py`、`contract/api_schemas.py`、`tenants/settings.py`
- Test: `tests/test_inventory_imports_api.py`、`tests/test_settings_api.py`

**Interfaces:**
- Produces（契約の変更）:
  - `InventoryImportDraft` に `file_name`、`version`、`created_at`、`applied_at`、`reflected_export_ids` を足し、`as_of` を日時に。`InventoryDiffRow` は今のまま（`product_id`、`product_code`、`current`、`new`）に `unchanged: bool` を足す。
  - `UnreadableRow` に `reason: str`（日本語の短い理由）を足す。
  - `ImportRejectedResponse { code: Literal["unsupported_type","too_large","too_many_rows","no_header","empty"] }`（400）。
  - `TenantSettings.inventory_column_map` を型にする: `InventoryColumnMap { code: str | None, quantity: str | None, sheet: str | None, header_row: int | None }`（すべて任意。空なら見出しの候補から探す）。
- Produces（API）:
  - `POST /inventory/imports`（admin、ファイル1つ）: 中身で形式を確かめる → 原本を Cloud Storage に置く（トランザクションの外。置き場所は `tenants/{t}/inventory-imports/{id}/{元のファイル名を安全にした名前}`）→ 会社の列の対応で読む → 今の在庫と比べた差分（マスタにある在庫品だけ。在庫の行が無ければ `current` は null。数が同じなら `unchanged: true`）と、読み取れなかった行・マスタにない品番を、`draft` の下書きとして1つのトランザクションで保存する。断る理由は 400 `ImportRejectedResponse`。
  - `GET /inventory/imports/{id}`（admin）。
  - `GET /inventory/imports`（admin、新しい順に20件）。
  - `POST /inventory/imports/{id}/discard`（admin、版番号付き。`draft` だけ。違えば 409）。
- 受注生産品の品番が在庫表にあれば、差分に入れず「読み取れなかった行」に「受注生産品のため在庫を持たない」の理由で入れる。

- [ ] **Step 1: 失敗するテストを書く**: `test_upload_creates_draft_without_touching_inventory`（在庫数も仮引当も変わらない）、`test_diff_marks_unchanged_and_missing_current`、`test_unknown_codes_and_unreadable_rows_listed`、`test_make_to_order_codes_are_not_stocked`、`test_column_map_from_settings_is_used`、`test_rejects_xls_with_code`、`test_discard_needs_version_and_draft`、`test_viewer_and_approver_cannot_import`（403）、`test_imports_isolated_per_tenant`、`test_settings_column_map_validation`（見出しの空文字・負の見出しの行は 422）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る（画面は型を通すだけの最小の手直し）。
- [ ] **Step 5: Commit** `feat(backend): inventory import drafts and the column map setting`

---

### Task 3: 反映と、選んだ CSV 出力の仮引当の片付け

**Files:**
- Modify: `services/backend/src/juhacchu/inventory/imports.py`、`api/app.py`、`contract/api_schemas.py`
- Test: `tests/test_inventory_apply.py`

**Interfaces:**
- Produces（API）: `POST /inventory/imports/{id}/apply`（admin）。体は `ApplyImportRequest { version, rows: list[InventoryDiffRow], as_of: datetime | None, reflected_export_ids: list[UUID] }`（今の `ApplyImportRequest` に `version` を足し、`as_of` を日時に。無ければ今）。
  1. 下書きの行を `FOR UPDATE` でロックし、状態が `draft` で版番号が合うことを確かめる（違えば 409 `ConflictResponse`、code は `version_conflict` か `invalid_state`）。
  2. 人が直した `rows` を確かめる（品番がその会社の在庫品にあり、`new` が0以上の整数。違えば 422 行の位置付き）。
  3. `reflected_export_ids` が、その会社の出力で、まだどの取り込みにも反映済みでないことを確かめる（違えば 409 `invalid_state`）。
  4. 在庫の行を品番IDの順に `FOR UPDATE` でロックし（在庫係と同じ順）、`on_hand` と `as_of` を書く（行が無ければ作る）。
  5. 選ばれた出力に含まれる注文（`orders.export_id` がその出力）の、有効な仮引当だけを片付ける（`cleared_at = 今`）。
  6. 選ばれた出力の `reflected_in_import_id` に、この取り込みの ID を書く。
  7. 下書きを `applied` にし、`applied_by`・`applied_at`・`reflected_export_ids`・版番号を書く。
  - 1〜7 は1つのトランザクション。
- `GET /exports` の応答の各出力に、反映済みかどうか（`reflected_in_import_id`）はすでにある。画面はこれで「未反映の出力」を選ぶ。

- [ ] **Step 1: 失敗するテストを書く**: `test_apply_updates_inventory_and_marks_exports`、`test_only_selected_exports_release_allocations`（選んだ出力の注文・選ばなかった出力の注文・未出力の確定した注文・処理中の注文が混ざった状態で、選んだ出力の注文の仮引当だけが片付く）、`test_apply_twice_is_409`、`test_concurrent_apply_applies_once`（2つのスレッドで同時に反映。片方だけ通り、在庫数と仮引当は1回分）、`test_apply_and_allocation_run_concurrently`（反映と在庫係の書き込みを同時に走らせ、行き詰まらずに終わる。終わったあと、各品番の有効な仮引当の合計が在庫数を超えたかどうかを確かめ、超えた場合は在庫係の止まる理由で人に回っていること）、`test_already_reflected_export_is_409`、`test_rows_validation_422`、`test_viewer_cannot_apply`、`test_other_tenant_import_is_404`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`、`make contract-check`、`cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): apply inventory imports and release allocations of the chosen exports`

---

### Task 4: 画面の本物版（取り込み・列の対応）

`apps/web/AGENTS.md` の決まり（TDD、検査、ステップの終わりの報告）に従う。

**Files:**
- Modify: `apps/web/src/app/master/InventoryImportDialog.tsx`・`ImportReview.tsx`・`MasterPage.tsx`、`apps/web/src/app/settings/`（列の対応の欄）、`apps/web/src/app/shared/data/live-data-source.ts`・`data-source.ts`・架空データ版、`apps/web/docs/spec/ui-spec.md`・`docs/live.md`
- Test: 各 `*.test.ts(x)`

**Interfaces:**
- Consumes: Task 2・3 の API と生成型。
- Produces:
  - 在庫の取り込み: ファイルを選ぶ → 下書きの差分の表（品目ごとに「今の在庫数 → 新しい在庫数」、変わらない行は薄く、マスタにない品番・読み取れなかった行（理由付き）は別に）→ 人が新しい数を直せる → 「この在庫表に反映済みの CSV 出力」を、未反映の出力の一覧（出力日時・件数）から選ぶ → 在庫数の時点（既定は今）を確かめる → 「反映」。反映するまで何も変わらないことを画面に書く。取り消しもできる。
  - 断られたとき（400 の理由のコード、409）を日本語の文で出す（ui-spec の文言の表に足す）。
  - 設定に「在庫の取り込みの列の対応」（品番の列の見出し・在庫数の列の見出し・シート名・見出しの行）を足す（admin だけが変えられる。空なら自動で探すことを書く）。
  - 「この機能はまだ使えません」の出どころ（在庫の取り込みの 501）を片付ける。写真の取り込みはまだ無いので、写真を選ぶ入口は出さない。
  - 架空データ版も同じ動きにする。

- [ ] **Step 1: 失敗するテストを書く**: 取り込みのダイアログ（下書きの表、直した数が反映の体に入る、未反映の出力だけが選べる、409 の文、400 の理由ごとの文）、設定の列の対応、`live-data-source.test.ts` の取り込みの呼び出し。
- [ ] **Step 2:** `pnpm test` で失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: 手で確かめる:** 手元（`scripts/dev.py`、`JUHACCHU_LLM=canned`、`pnpm dev:local`）で、`suzuki@example.com`（admin）で `data/samples/inventory-sheets/` の在庫表を取り込み → 差分を直して → 未反映の出力を1つ選んで反映 → 在庫数と仮引当が変わったことを品番マスタ・在庫の画面で確かめる。画面の写しを `apps/web/docs/live/` に足す。自分が起動したものだけを最後に止める。
- [ ] **Step 6: Commit** `feat(web): live inventory import with diff review and export reflection`

---

### Task 5: 読み誤りへの守り

**Files:**
- Create: `services/backend/src/juhacchu/pipeline/guards.py`
- Modify: `pipeline/extraction.py`・`pipeline/matching.py`（止まる理由に足す）、`orders/edits.py`（単位の修正）、`llm` の保存の上限、`apps/web/src/app/shared/domain/order-edit.ts`・候補のカード
- Test: `tests/test_guards.py`、`tests/test_extraction.py`、`tests/test_order_edits.py`、画面のテスト

**Interfaces:**
- Produces: `order_number_shape(s: str) -> str`（数字は `9`、英大文字は `A`、英小文字は `a`、かな・漢字は `あ`、記号と空白はそのまま。連続は1つにまとめない（長さも見るため））。
- Produces: 読取係の止まる理由（取引先が決まっているときだけ。手がかりはその取引先の確定した注文（`confirmed`）の新しい順に最大20件）:
  - **注文番号の形**: 確定した注文が3件以上あり、その形が2種類以下で、今回の注文番号の形がどれとも違う: `注文番号「{今回}」が、この取引先のいつもの形（例: {直近の確定した注文番号}）と違います。確かめてください。`
  - **注文番号の重複**: 同じ取引先に、差し戻し以外で同じ注文番号の注文がすでにある: `この取引先から同じ注文番号の注文（#{受注番号}）がすでにあります。重複していないか確かめてください。`（手がかりの数に関係なく出す）
  - **単価の列の読み落とし**: 確定した注文が3件以上あり、そのすべてで単価のある明細があったのに、今回は全明細の単価が空: `この取引先の注文書にはいつも単価がありますが、今回は読み取れませんでした。確かめてください。`
- Produces（照合のやり直し）: 承認で明細の単位を直したら、その明細の品番が人の選んだもの（`product_locked`）でなければ照合からやり直す（`restart_stage` の表に足す。設計書7.2 規則5の表と17章を直す）。画面の `order-edit.ts` も同じ判定にする。
- Produces（候補の見え方）: 照合の候補に足した「同じ品名の品番」（段4の S10）が4番目になって画面のカードに出ない件を、候補の並びで同じ品名の品番を3件目より前に置くことで直す（照合係の `match_candidates` の並び）。
- Produces（保存の上限）: 読取の AI の答え（`stage_runs.output` の `llm`）は、JSON で 64KB を超えたら切り詰めて「切り詰めた」印を付ける。

- [ ] **Step 1: 失敗するテストを書く**: `test_order_number_shape`、`test_order_number_guard_needs_history`（確定が2件以下なら何も言わない）、`test_order_number_guard_flags_new_shape`、`test_order_number_guard_allows_known_shapes`、`test_duplicate_order_number_flagged`（差し戻した注文は数えない）、`test_price_column_guard`（いつも単価がある取引先で全部空 → 理由、手がかりが足りない・単価の無い取引先 → 何も言わない）、`test_unit_edit_restarts_matching_unless_locked`、`test_same_name_sibling_within_first_three`、`test_llm_output_capped`、画面の `order-edit` のテスト。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check`（契約を変えたら `make contract-check` と画面の検査）が通る。
- [ ] **Step 5: Commit** `feat: guards against confident misreads (order-number shape and duplicates, missing price column, unit edits)`

---

### Task 6: 守りの効き目を、記録した結果で試算する

**Files:**
- Create: `data/eval/guards.py`
- Modify: `data/eval/run_eval.py`（`run.json` に在庫・入荷予定の CSV の sha256 を残す）、`data/eval/README.md`
- Create: `data/eval/reports/<日付>-guards.md`
- Test: `tests/test_eval_guards.py`

**Interfaces:**
- Produces: `guards.py --runs <round1 の場所> <holdout-round1 の場所>` … 記録した結果（本物の Gemini の読み取り）に、Task 5 の守りを当てて試算する。手がかり（その取引先の確定した注文）は、同じ組の同じ取引先のほかの注文を「確定した」とみなして作る（1件ずつ抜いて、残りを手がかりにする）。数えるもの: 注文番号が正しい注文で誤って止めた数（誤報）、注文番号が誤っていた注文で止めた数（捕まえた数。段4の order-0015 を含む）、単価の列の守りの誤報。本物の Gemini は呼ばない。
- 守りの決まり（3件以上・2種類以下）を変えたときの表も出す。決まりを変えるかは、表を報告に残したうえで決める（判断。誤報を増やす方向には変えない）。
- `run.json` に `data/samples/inventory.csv`・`inbound.csv` の sha256 を足す（段4の M4）。

- [ ] **Step 1: 失敗するテストを書く**: `test_guard_simulation_counts_false_alarms_and_catches`（小さな記録と正解から）、`test_run_json_records_inventory_hashes`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装し、段4の round1・holdout の記録で試算して報告を書く。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(eval): simulate the misread guards on recorded runs`

---

### Task 7: 本番に出し、取り込みを本物で確かめる

**この作業の前に、人に確認してから始める**（本番の DB の移行とデプロイ）。

**Files:**
- Modify: `infra/deploy/README.md`・`smoke.sh`（取り込みの確認を足す）、設計書17章（追記）

- [ ] **Step 1:** `juhacchu_migrator` でマイグレーション 0008 を流す。
- [ ] **Step 2:** backend（worker・api）を出し、そのあと画面を出す（段4で決めた順）。
- [ ] **Step 3: 確かめる:** 見本の会社で、`data/samples/inventory-sheets/` の在庫表を取り込み → 差分を確かめる → 未反映の出力を選んで反映 → 在庫数が変わり、選んだ出力の注文の仮引当だけが片付いたことを API で確かめる。これで、デモを繰り返して減っていた見本の会社の在庫も戻る（手で SQL を流す代わりの、正式な戻し方になる）。
- [ ] **Step 4:** 設計書17章に「段5の実装で決めたこと」を足す（取り込みの形式と上限、列の対応の探し方、反映のロックの順、仮引当の片付け方、守りの決まりと試算の結果）。`docs/backend/carry-over.md` の段4の持ち越しのうち済んだものに印を付ける。
- [ ] **Step 5: Commit** `chore(infra): deploy stage 5 inventory import and guards`
