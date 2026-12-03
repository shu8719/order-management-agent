# 評価（段4）

架空の注文書50枚（評価の組）を、手元の PostgreSQL の上で本物のパイプライン（`juhacchu` の
`ingest_document`・`run_stage`）に流し、注文ごとの結果を JSON に書き出す。設計書15章の指標を、
同じ50枚でいつでも同じ手順で測り直すための仕組み。本番の DB・会社・Cloud Tasks・Firestore・
Storage には触らない。

## 1. 評価の組を作る（`make_set.py`）

```
uv run --project services/backend python data/eval/make_set.py --set v1 \
    --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"
```

- 組 `v1` の設定は固定: seed `20261205`、50枚、発行日の起点 `2026-11-02`（`--issue-from`）、
  取引先1社につき5枚（`C001`〜`C010`。i 枚目の取引先は `C00(i mod 10 + 1)`）。手書き風の数量は使わない。
- PDF と正解 JSON は `sets/v1/files/` に書く（commit しない）。`sets/v1/manifest.json`
  （設定・書体の名前と sha256・生成器の版・各ファイルの sha256）だけを commit する。
- 生成器の版は、出力を決める入力（`data/dummy/generate.py`・`templates.py`・
  `data/samples/customers.csv`・`products.csv`）の sha256 から決める。
- 目録があるときは、作り直した結果が目録と合わなければ何も書き換えずに止まる。
  `--check` は一時フォルダに作り直して比べるだけ（合わなければ終了コード 1 と、合わない所の一覧）。
- 書体が違えば PDF のバイトが変わる（目録の `font` と同じ書体を使う）。Pillow・numpy・
  pypdfium2 の版（目録の `libraries`。合わないときの手がかりとして `--check` に出す）が変わっても
  変わりうる。合わなくなったら、同じ組を直さずに、新しい組の名前（`v2` など）を
  `make_set.py` の `SETS` に足して作る（前の組の結果と比べられなくなるため）。

## 2. 流す（`run_eval.py`）

```
docker compose up -d postgres                          # リポジトリの根で
uv run --project services/backend python services/backend/scripts/dev.py setup   # 初回だけ
uv run --project services/backend python data/eval/run_eval.py --set v1 --llm canned
uv run --project services/backend python data/eval/run_eval.py --set v1 --llm vertex \
    --project <Vertex AI を使える project> --label baseline
```

- 接続先は `scripts/dev.py` と同じ手元の DB（`--app-db-url`・`--operator-db-url` で変えられる）。
  エミュレータは要らない。次のどれかに当たれば、何も作らずに断る（app・operator の両方の接続で）:
  - ホストが `localhost`・`127.0.0.1`・`::1` でない。URL に `host`・`hostaddr`・`service` の引数がある。
  - 環境変数 `PGHOSTADDR`・`PGSERVICE` がある（libpq は URL が localhost でも接続先を変える）。
  - つないだ先に役割 `cloudsqlsuperuser` がある（Cloud SQL。`infra/deploy/config.sh` は
    Cloud SQL Auth Proxy を `127.0.0.1:15432` で開くので、ホストだけでは見分けられない）。
- `files/` の中身が目録と合わなければ断る（`make_set.py` で作り直す）。
- 回ごとに新しい会社 `評価 v1 <日時>` を作り（設定は既定値。在庫を管理する）、見本のマスタ・在庫・
  入荷予定（`data/samples/`）を `load_masters` で入れる。利用者は作らない。同じ組を何度流しても、
  二重取り込みにならずに毎回50件が流れる。評価の会社は消さない（後から DB で調べられる）。
- 各 PDF の受け取った日時は、正解 JSON の `issue_date` の日本時間 9:00（年の無い日付の補い方を
  正しく採点できるように）。
- 品番マスタの埋め込みは、注文を流す前に会社ごとに1回だけ作る（トークン数は `run.json` の
  `master_embedding`。注文ごとの照合の `stage_runs` には入らない）。
- 注文は既定で1つずつ順に流す（`--workers 1`。1つの注文の段階も順に）。在庫は50件で共有する
  ので、`--workers` を1より多くすると、引当の順（＝在庫係の判定と止まった理由）が回ごとに変わる。
  **報告に使う回は `--workers 1` で流す**（2以上は形を確かめる・急ぐときだけ）。
- `retry`・`busy` は 2・4・8…秒（30秒まで）待ってから同じ段階を再配信する（Cloud Tasks と同じく
  `max_task_attempts` 回まで。`run.json` に残す）。`busy` のまま配信を使い切った注文は
  `incomplete: true`（`run.json` の `counts.incomplete`）。人の承認はしない。止まった所
  （確認待ち・最終承認待ち・失敗）で終わる。
- `--llm vertex` は、流す前に見積もり（50件 × 段階の平均トークン数 `AVG_TOKENS` × 単価）を出し、
  `y` で確かめてから流す（`--yes` で省く）。`AVG_TOKENS` は大まかな見込みで、基準線の評価の後に
  実測の平均で置き換える。単価は `data/eval/prices.json`（無ければトークン数だけ出す）:

```json
{"currency": "USD", "models": {"gemini-3.5-flash": {"input_per_1m": 0.3, "output_per_1m": 2.5}}}
```

- `--llm canned` は決まった応答（どの注文も取引先 C001・見本の3行）。結果の形を確かめる用で、
  正解率には意味がない。

## 3. 結果の形

`data/eval/runs/<日本時間の日時>-<label>/`（commit しない）。

`run.json`: 組・label・`llm`・Vertex の project・モデル（`models`）・場所（`locations`）・
プロンプトの版・確認の基準の値（`review_criteria`）・`manage_inventory`・コードの commit
（`git.commit`・`git.dirty`）・組の目録の sha256・評価の会社・スレッド数・`max_task_attempts`・
部品の版（`libraries`）・品番マスタの埋め込み・開始と終了の時刻・件数（`counts.orders`・
`counts.incomplete`・最後の状態ごと・最後の段階ごと）。

`results.jsonl`（1行に注文1件。終わった順）:

| 項目 | 中身 |
|---|---|
| `file` | 組のファイル名（正解 JSON は同じ名前の `.json`） |
| `receipt_no`・`order_id` | 受付番号・注文ID |
| `received_at` | 取り込んだ日時（= `issue_date` の日本時間 9:00） |
| `status_path` | 状態の流れ `[{stage, status, at}]`（`at` は記録した実時間。取り込み〜止まるまで） |
| `final` | 最後の `{stage, status}` |
| `review_reasons` | 止まった理由（確認待ちのとき） |
| `incomplete` | 止まった所まで進まなかった（`busy` のまま配信を使い切った等）なら true |
| `failure` | `failed` のときの最後の失敗 `{stage, attempt, error_class}`（例外の型の名前だけ） |
| `header` | `customer_code`（受付が決めた取引先）・`order_number`・`requested_date`・`header_confidence` |
| `lines` | 明細 `line_no`・`raw_name`・`raw_code`・`quantity`・`unit`・`unit_price`・`confidence`（項目ごと）・`product`（照合が決めた `{id, code}` か null）・`match_candidates`（`{product_id, code, name, score}`）・`allocation_outcome`・`reply_date` |
| `extraction_output` | 読取の段階の確定した `stage_runs.output` |
| `stage_runs` | 試行ごとの `stage`・`attempt`・`outcome`・`model`・`input_tokens`・`output_tokens`・`duration_ms`・`input`・`output`・`error_class` |
| `ingested_at`・`stopped_at`・`elapsed_ms` | 取り込みを始めてから止まるまでの実時間 |

明細と見出しの値は、人の修正が入らないので読取の値そのもの（品番・候補は照合、
`allocation_outcome`・`reply_date` は在庫係が書いた値）。
