# 受発注AI 段4（測る）実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 架空の取引先10社分の書式でダミー注文書50枚の評価の組を作り、本物の Gemini・埋め込みで受付〜回答を流して、設計書15章の指標をいつでも同じ手順で測れるようにする。結果をもとに確認の基準を決め直し、照合の持ち越しを直し、誤りの多い所を改良して、達成目標（項目単位の抽出正解率90%以上、品番照合の正解率（上位3件以内）95%以上）に届かせる。

**Architecture:** 評価は手元で行う。`data/eval/` のスクリプトが、手元の PostgreSQL（docker compose）に評価用の会社をその回ごとに作り、見本のマスタ・在庫を入れ、各 PDF を `ingest_document` で取り込み、`run_stage` を同じプロセスの中で順に呼んで各段階を進める（Cloud Tasks・Firestore・Cloud Storage は使わず、タスクは手元の列に積み、原本は一時フォルダに置き、表示用の書き込みは記録するだけ）。Gemini と埋め込みは本物（`VertexLlm`、手元の ADC）を呼ぶ。止まった段階・理由・`stage_runs`・明細を JSON に書き出し、別のスクリプトが正解 JSON と比べて採点し、Markdown の報告を作る。本番の会社には触らない。

**Tech Stack:** 段3と同じ（Python 3.13 / uv / SQLAlchemy / pytest、`juhacchu` パッケージをそのまま import）。評価のスクリプトは `services/backend` の環境で `uv run --project services/backend python data/eval/...` として動かす。

**Spec:** `docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`（以下「設計書」）。特に 3章の達成目標、7.3（確認の基準）、15章（評価の指標と、`data/` に置いて同じ50枚でいつでも測り直すこと）、17章（段0〜3の追記）。持ち越し: `docs/backend/carry-over.md` の「段3の実装で見つかり、段4以降に持ち越すもの」の「段4（評価）で扱う」。

**この計画の範囲:** 設計書14章の段4。チャレンジ目標（メール受信・別名の学習・ローカルLLMの比較・写真の在庫取り込み）と在庫の取り込み（段5）は含めない。ただし、ローカルLLMの比較を後で足せるよう、評価の実行器はモデルの入口（`Llm`）を差し替えられる形にする。

**ブランチ:** `feat/stage4`（`feat/stage3` の f9e07ad から。PR #4 がマージされたら main との差分は段4だけになる）。

## Global Constraints

- 段3の Global Constraints はすべてそのまま有効（uv / pnpm のみ、`make -C services/backend check`、テストで本物の Gemini・Firebase・GCP を呼ばない、架空のデータだけ、秘密を出さない、Co-Authored-By の行 など）。
- 評価の実行器は、**本番の DB・会社・Cloud Tasks・Firestore・Storage に触らない**。手元の PostgreSQL（`docker compose up -d postgres`、`scripts/dev.py setup` と同じ用意）だけを使う。接続先が手元（`localhost` / `127.0.0.1`）でなければ起動を断る。
- 本物の Vertex AI を呼ぶのは、評価を「本番の設定で流す」ときだけ（`--llm vertex`）。既定は `--llm canned`（決まった応答）で、テストと手元の試しはこれで行う。費用の見積もり（トークン数 × 単価表）を報告に必ず出す。
- 評価の組は、同じ設定（seed・枚数・発行日の起点・書式の版）から、バイト単位で同じ PDF と正解 JSON を作り直せること。生成物は commit せず、組の設定と各ファイルの sha256 を書いた目録（`manifest.json`）だけを commit する。
- 正解率の数え方（どの項目をどう比べるか、何を正解とみなすか）は Task 3 で決めた規則に固定し、報告に書く。改良のたびに数え方を変えない。
- 確認の基準の既定値を変えるときは、評価の結果（どの値で、止まる注文の割合と、見逃す誤りの割合がどうなるか）を報告に残し、設計書17章に書く。

## Review Focus

1. **評価が本番に触れる** → 接続先が手元でないとき、実行器は何もせずに断る。→ Task 2 のテスト `test_refuses_non_local_database`。
2. **同じ組を2回流すと、二重取り込みで2回目が空振りする** → 実行器はその回ごとに新しい会社を作るので、毎回50件が流れる。→ Task 2 のテスト `test_each_run_uses_a_fresh_tenant`。
3. **読取が明細の行を1行飛ばした・増やした** → 採点で行がずれて、後ろの行がすべて誤りになる（実際より悪く見える）。→ 行の対応づけを決めた規則で行う。→ Task 3 のテスト `test_line_alignment_survives_a_missing_line`。
4. **年の無い日付** → 評価の取り込み日時を正解 JSON の `issue_date` にそろえるので、読取の年の補い方を正しく採点できる。→ Task 2 のテスト `test_ingest_uses_issue_date_as_received`。
5. **途中で失敗（`failed`）した注文** → 採点から消えず、「失敗」として数える（正解率の分母に入れ、失敗の理由を報告に出す）。→ Task 3 のテスト `test_failed_orders_count_against_accuracy`。

---

## ファイル構成（この計画で作る・変えるもの）

```
juhacchu-ai/
├── data/samples/                    取引先10社・品番40件に広げる（Task 1）
├── data/dummy/templates.py          10社分の書式（取引先ごとに決まった書式と書き癖）（Task 1）
├── data/dummy/generate.py           取引先ごとの書式・書き癖、傾きの角度を正解に残す（Task 1）
├── data/eval/
│   ├── README.md                    評価の流し方・数え方・目標
│   ├── make_set.py                  評価の組を作る（Task 2）
│   ├── sets/v1/manifest.json        組の設定と sha256（commit する。PDF と JSON は commit しない）
│   ├── run_eval.py                  手元で流す実行器（Task 2）
│   ├── score.py                     採点と報告（Task 3）
│   ├── tune.py                      基準の見直し（Task 4）
│   ├── prices.json                  モデルごとの単価（Task 3）
│   └── reports/                     報告（commit する）
├── services/backend/src/juhacchu/pipeline/matching.py   持ち越しの修正（Task 5）
└── services/backend/tests/test_eval_*.py                評価のスクリプトのテスト
```

---

### Task 1: 取引先10社分の書式

**Files:**
- Modify: `data/samples/customers.csv`・`products.csv`・`inventory.csv`・`README.md`（今の行は残して広げる）
- Modify: `data/dummy/templates.py`・`generate.py`・`README.md`
- Test: `services/backend/tests/test_dummy_generator.py`

**Interfaces:**
- Produces: 見本のマスタを取引先10社・品番40件に広げる（すべて架空。似た品名・型番の品目を混ぜる。例: M8x30 と M8x35、6204ZZ と 6205ZZ、同じ品名で単位違い）。在庫は在庫品の分。今の `C001`〜`C005`・`P-1001` などはそのまま残す（`order-sample-01.pdf` と段3の試しが使う）。
- Produces: 取引先ごとに決まった書式と書き癖（`data/dummy/templates.py` に `CUSTOMER_STYLES: dict[str, Style]`）。`Style` は、書式（10社で少なくとも6種類。今の `grid`・`plain`・`right` に、見出しの位置・列の順・単価の有無・品番の欄が無い・注文番号の書き方・日付の書き方（和暦・スラッシュ・年なし）などが違うものを足す）、品名の書き癖（略称・全角半角・型番の区切り）、品番を書くかどうかの割合。同じ取引先の注文書は、いつも同じ書式で出る（実際の取引先と同じ）。
- Produces: 正解 JSON に `template`（書式の名前）と `skew_deg`（掛けた傾きの角度）を足す（今の `variations` の文字列もそのまま残す）。
- 書式の数え方: 「10社分の書式」は、取引先10社がそれぞれ自分の `Style` を持つこと（書式の型が同じでも、列の順・書き癖・日付の書き方が違えば別の書式として数える）。
- README に、班のリサーチ担当が取引先の書式を1社足す手順（`CUSTOMER_STYLES` に1行、必要なら `templates.py` に関数を1つ）を書く。

- [ ] **Step 1: 失敗するテストを書く**: `test_ten_customers_each_have_a_style`、`test_same_customer_same_template`、`test_at_least_six_layouts`、`test_truth_has_template_and_skew`、`test_masters_have_confusable_products`（似た品番・品名の組が5組以上）、既存の `test_same_seed_same_output` と `test_truth_matches_masters` を広げたマスタで通す。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。見本として、書式ごとに1枚ずつ `data/dummy/examples/` を作り直す（日本語の書体は macOS の `/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc`）。
- [ ] **Step 4:** `make -C services/backend check` が通る。
- [ ] **Step 5: Commit** `feat(data): ten customer order formats and a wider sample master`

---

### Task 2: 評価の組と、手元で流す実行器

**Files:**
- Create: `data/eval/make_set.py`、`data/eval/run_eval.py`、`data/eval/README.md`、`data/eval/sets/v1/manifest.json`
- Modify: `.gitignore`（`data/eval/sets/*/files/`、`data/eval/runs/`）
- Test: `services/backend/tests/test_eval_runner.py`

**Interfaces:**
- Produces: `make_set.py --set v1 --font <ttf/ttc>` … 評価の組 `v1` を `data/eval/sets/v1/files/` に作る。設定は固定（seed 20261205、50枚、`--issue-from 2026-11-02`、取引先1社につき5枚）。`manifest.json` に設定・生成器の版・各ファイルの sha256 を書く。もう一度作ったとき sha256 が合わなければ止まる（`--check`）。
- Produces: `run_eval.py --set v1 [--llm canned|vertex] [--label <名前>] [--workers 4]` … 次を行い、`data/eval/runs/<日時>-<label>/` に結果を書く。
  1. 接続先が手元の PostgreSQL であることを確かめる（違えば断る）。
  2. 評価用の会社を新しく作り（名前は `評価 v1 <日時>`）、見本のマスタ・在庫・入荷予定を `load_masters` で入れる。
  3. 各 PDF を `ingest_document` で取り込む。`now` は正解 JSON の `issue_date` の日本時間 9:00。
  4. 手元のタスクの列が空になるまで `run_stage` を同じプロセスで呼ぶ（`--workers` 本のスレッドで注文ごとに並べる。Cloud Tasks の代わりに手元の列、Storage の代わりに一時フォルダの `LocalBlobStore`、Firestore の代わりに記録だけの `SummaryStore`）。人の承認はしない（止まったところで止める）。
  5. 注文ごとに、取り込みから止まるまでの状態の流れ（段階・状態・時刻）、止まった理由、明細（読取の値・決まった品番・候補・確信度・在庫係の判定）、`stage_runs`（段階・試行・結果・モデル・トークン数・所要時間・出力）を `results.jsonl` に、実行の設定（モデル・場所・基準の値・コードの commit）を `run.json` に書く。
- `--llm vertex` のときは、最初に見積もり（50件 × 段階の平均トークン数 × 単価表）を出してから流す。`--llm canned` は決まった応答で流れる（結果の形を確かめる用）。
- 評価のスクリプトは `juhacchu` の部品をそのまま使い、パイプラインの処理を写し直さない。

- [ ] **Step 1: 失敗するテストを書く**（DB は testcontainers、`--llm canned`、3枚の小さな組）: `test_refuses_non_local_database`、`test_each_run_uses_a_fresh_tenant`（2回流して2回とも全件が流れる）、`test_ingest_uses_issue_date_as_received`、`test_results_have_status_path_lines_and_stage_runs`、`test_manifest_check_detects_changed_files`、`test_runner_never_calls_cloud_adapters`（Cloud Tasks・Firestore・GCS の部品を作らない）。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。手元で `make_set.py --set v1` と `run_eval.py --set v1 --llm canned` を流し、結果の件数が50であることを確かめる。
- [ ] **Step 5: Commit** `feat(eval): fixed evaluation set and a local runner for the real pipeline`

---

### Task 3: 採点と報告

**Files:**
- Create: `data/eval/score.py`、`data/eval/prices.json`
- Modify: `data/eval/README.md`（数え方）
- Test: `services/backend/tests/test_eval_score.py`

**Interfaces:**
- Produces: `score.py <run の場所> --set v1` … 正解 JSON と結果を比べ、`data/eval/reports/<日付>-<label>.md` と `.json` を書く。
- 数え方（この Task で固定する）:
  - **項目単位の抽出正解率**: 見出し3項目（取引先コード＝受付が決めた取引先、注文番号、希望納期）と、明細ごとの5項目（品名、品番＝読取が読んだ品番、数量、単位、単価）。品番が印字されていない行（`code_printed: false`）の品番は、読取の採点から除く（照合で採点する）。比べ方: 文字列は NFKC・前後の空白を除いてから一致、数値は値の一致、日付は日付の一致。読取の値は、人の修正の前（読取の段階の `stage_runs.output`）を使う。
  - **行の対応づけ**: 正解の行と読取の行を、品名の類似度（正規化した文字列の編集距離）と行の順で対応づける（Hungarian 法、または順序を保つ動的計画法。どちらにするかは実装者が決め、README に書く）。対応の付かなかった正解の行の項目はすべて誤り、余分に読んだ行は「余分な行」として別に数える。
  - **品番照合の正解率**: 正解の行ごとに、照合が決めた品番が正解の品番と一致するか（上位1件）、候補の上位3件に正解が入るか（上位3件以内）。決めた品番があれば上位1件はそれ、無ければ候補の1位。
  - **途中で止まらずに最終承認待ちまで進んだ割合**、止まった段階と理由の内訳、`failed` の件数と理由（`failed` の注文の項目は誤りとして数える）。
  - **無修正承認率の見込み**: 最終承認待ちまで進み、かつ見出しと明細の全項目と品番が正解と一致した注文の割合（人の承認は流さないので見込みとして出す）。
  - **確認の基準の当たり具合**: 誤っていた項目のうち、止まった理由で人に知らされたものの割合（見逃しの少なさ）と、止まった理由のうち実際に誤りがあったものの割合。
  - **1件あたりの処理時間**（取り込みから止まるまで。平均・中央値・90%点）と**費用**（`stage_runs` のトークン数 × `prices.json` の単価。単価は日付と出典の URL を書いて置き、確かめていない値はそう書く）。
- 報告の冒頭に、達成目標（抽出90%以上、照合の上位3件以内95%以上）との比較を表で出す。取引先ごと・書式ごと・ゆらぎごとの内訳も出す。

- [ ] **Step 1: 失敗するテストを書く**（手で作った小さな結果と正解）: `test_header_and_line_fields_scored`、`test_uncoded_lines_excluded_from_extraction_code_score`、`test_line_alignment_survives_a_missing_line`、`test_extra_lines_counted_separately`、`test_top1_and_top3_matching`、`test_failed_orders_count_against_accuracy`、`test_flag_recall_and_precision`、`test_cost_from_tokens_and_prices`、`test_report_has_target_table_and_breakdowns`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `make -C services/backend check` が通る。Task 2 の canned の結果を採点して、報告ができることを確かめる。
- [ ] **Step 5: Commit** `feat(eval): scoring against ground truth with a markdown report`

---

### Task 4: 本物で最初の評価（基準線）

**この作業の前に、人に確認してから始める**（本物の Vertex AI を呼ぶ費用）。

**Files:**
- Create: `data/eval/reports/<日付>-baseline.md`・`.json`
- Modify: `data/eval/README.md`（結果の要約）

- [ ] **Step 1:** `run_eval.py --set v1 --llm vertex --label baseline` を流す（見積もりを報告に書く）。
- [ ] **Step 2:** `score.py` で採点し、報告を commit する。
- [ ] **Step 3:** 報告から、誤りの多い順に上位5つの原因の分類（例: 読取の品名の表記ゆれ、年の補い、似た品番の取り違え、傾きの補正のしすぎ・不足、単価の欄の読み落とし）を、件数と例（注文と行）付きで報告の末尾に書く。これが Task 6 の入力になる。
- [ ] **Step 4: Commit** `docs(eval): baseline evaluation on set v1`

---

### Task 5: 照合の持ち越しの修正と、基準の見直し

**Files:**
- Modify: `services/backend/src/juhacchu/pipeline/matching.py`、`contract/api_schemas.py`（基準の既定値）、`settings.py` または `ReviewCriteria`（`MATCH_MARGIN_MIN` を会社の設定に移す）
- Create: `data/eval/tune.py`
- Modify: 設計書17章
- Test: `services/backend/tests/test_matching.py`、`tests/test_eval_tune.py`

**Interfaces:**
- 持ち越しの修正（`carry-over.md` の「段4（評価）で扱う」の照合の項目）:
  - 埋め込みの1回の保存が0件だったら、途中で戻らずに止めて再試行にする（一部だけ埋め込まれた品番で探さない）。
  - ベクトル検索の問い合わせで code・name・単価も取り、読んだ時点の一覧に無い行を候補から落とさない。
  - 判断は丸める前の類似度で行い、保存と表示だけ丸める。
  - テストの抜け（人が決めた行の数量・単価の理由、差がちょうど 0.05、品番・品名の一致が2件あるときにベクトル検索へ進む）を足す。
  - 埋め込みの応答にトークン数が無いときは 0 ではなく null にし、報告で「不明」と出す。
- `MATCH_MARGIN_MIN` を `ReviewCriteria.match_margin_min`（既定 0.05、0〜1）に移し、会社ごとに変えられるようにする（設定画面の表示は今の基準の欄に1行足す）。
- `tune.py <run の場所> --set v1` … 結果の確信度と類似度（1位・2位）から、`extraction_confidence_min`・`match_similarity_min`・`match_margin_min` を変えたときの「止まる注文の割合」と「誤りの見逃し率」を計算して表にする（パイプラインを流し直さない）。見逃し率5%以下で止まる割合がいちばん小さい値を推奨として出す。
- 推奨値を既定値に入れるかは、表を報告に残したうえで決める（判断。見逃しを増やす方向には変えない）。決めた値と理由を設計書17章に書く。
- 傾き補正: 正解の `skew_deg` と前処理の推定角度を比べ、補正の基準（1.3倍）を変えたときの補正しすぎ・不足の件数を表にする（`preprocess.estimate_skew` を組の画像に当てるだけ。Gemini は呼ばない）。

- [ ] **Step 1: 失敗するテストを書く**: 照合の修正ごとのテスト、`test_margin_is_a_tenant_setting`、`test_tune_table_from_recorded_scores`（小さな記録から表と推奨値）、`test_skew_table_from_truth`。
- [ ] **Step 2:** 走らせて失敗を確かめる。
- [ ] **Step 3:** 実装する。Task 4 の結果で `tune.py` を流し、表を `data/eval/reports/<日付>-tuning.md` に残す。
- [ ] **Step 4:** `make -C services/backend check`、契約を変えたので `make contract-check` と `cd apps/web && pnpm check && pnpm test` が通る。
- [ ] **Step 5: Commit** `feat(backend): matching carry-overs, tenant margin setting, and threshold tuning from evaluation`

---

### Task 6: 誤りの多い所の改良と、測り直し

**この作業で本物を流す前に、人に確認する**（費用）。

**Files:**
- 改良の対象は Task 4 の報告の上位の原因で決まる（読取のプロンプト・前処理の値・品名と品番の正規化の規則・候補の並べ替え など）。
- Create: `data/eval/reports/<日付>-round1.md`

**Interfaces:**
- Task 4 の報告の上位の原因から、直す順に3つまで選び、それぞれについて「何を変えるか・どのテストで確かめるか」を報告に書いてから直す。プロンプトを変えたら版（`PROMPT_VERSION`）を上げる。
- 直したら `run_eval.py --set v1 --llm vertex --label round1` で測り直し、基準線と並べて比べる表（指標ごとの増減）を報告に出す。下がった指標があれば理由を書く。
- 達成目標に届かなかった指標は、届かない理由と次の手（段5以降・チャレンジ目標のどれで扱うか）を報告に書く（届かないまま改良を続けて、評価の組に合わせ込みすぎない。組 v1 とは別の seed で作った組 `v1-holdout`（20枚）でも測り、v1 だけ上がっていないかを確かめる）。

- [ ] **Step 1:** 選んだ原因ごとに、失敗するテスト（その原因を再現する小さな例）を書いて失敗を確かめる。
- [ ] **Step 2:** 直す。
- [ ] **Step 3:** `make -C services/backend check` が通る。
- [ ] **Step 4:** 測り直し（v1 と v1-holdout）、報告を commit する。
- [ ] **Step 5:** 設計書17章に「段4の評価の結果と、決めたこと」（基準の値、プロンプトの版、達成目標との比較、残った課題）を足す。
- [ ] **Step 6: Commit** `feat: improvements from evaluation round 1 with re-measured results`
