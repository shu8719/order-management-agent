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
{"currency": "USD", "as_of": "2026-12-04",
 "models": {"gemini-3.5-flash": {"input_per_1m": 1.5, "output_per_1m": 9.0,
                                 "source": "https://cloud.google.com/vertex-ai/generative-ai/pricing",
                                 "as_of": "2026-12-04", "note": "…"}}}
```

  100万トークンあたりの米ドル。モデルごとに出典の URL（`source`）と確かめた日（`as_of`）を書く。
  確かめていない値は `null` と `"unverified": true` にする（見積もりと報告の費用は「不明」になる。
  推測の値を入れない）。今の値は Vertex AI の料金のページの Standard・location global・
  入力 200K トークン以下の単価（2026-12-04 に読んだもの）。埋め込み（gemini-embedding-001）は
  表に Global の値しか無く、評価では asia-northeast1 で呼ぶ（`note` に書いた）。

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
| `extraction_output` | 読取の段階の確定した `stage_runs.output`（`line_count`・`threshold`） |
| `extraction_raw` | 読取の AI の答えそのもの（係の確かめ `clean` の前。`ExtractionOutput` の形で、項目ごとに `value`・`confidence`）。読取が確定していなければ null。`stage_runs` の `output` からは除き、ここに1回だけ書く |
| `stage_runs` | 試行ごとの `stage`・`attempt`・`outcome`・`model`・`input_tokens`・`output_tokens`・`duration_ms`・`input`・`output`・`error_class` |
| `ingested_at`・`stopped_at`・`elapsed_ms` | 取り込みを始めてから止まるまでの実時間 |

明細と見出しの値は、人の修正が入らないので読取の値そのもの（品番・候補は照合、
`allocation_outcome`・`reply_date` は在庫係が書いた値）。

## 4. 採点（`score.py`）

```
uv run --project services/backend python data/eval/score.py data/eval/runs/<日時>-<label> --set v1
```

- 組の正解 JSON（`sets/v1/files/*.json`）と結果を比べ、`reports/<日本時間の実行日>-<label>.md` と
  `.json` を書く（commit する）。同じ回をもう一度採点すると上書き、同じ日・同じ label の別の回は
  `-2` を付けて残す。`run.json` の組の目録の sha256 が今の `manifest.json` と違えば断る。
- 報告の順: 達成目標との比較の表（抽出90%以上、照合の上位3件以内95%以上）→ 指標（分子/分母付き）→
  取引先ごと・書式ごと・ゆらぎごとの内訳 → 確認の基準の当たり具合 → 処理時間と費用 → 誤りの例
  （最大20件）→ 数え方。`.json` には注文ごとの点も入る（Task 4 以降の分析用）。
- `--llm canned` の回の報告は、冒頭にその旨を出す（正解率には意味がない）。

### 数え方（固定。改良のたびに変えない）

**読取の値**: 人の修正の前・読取の係の確かめ（`clean`）の後の値（結果の `header`・`lines`。係が
確かめて見せる値そのもの）。AI の答えそのもの（`extraction_raw`）は採点に使わず、誤りの例に
並べるだけ（`clean` が空にした値 ― 読めない日付・範囲外の数量 ― の元の答えが分かる）。

**項目単位の抽出正解率**: 見出し3項目（取引先＝受付が決めた取引先、注文番号、希望納期）と、正解の
明細の行ごとに5項目（品名、品番＝読取が読んだ品番、数量、単位、単価）。項目の数は正解で決まる
（その回で読めた行の数に依らない）。

- 達成目標の分母（判断 S7）: 読取が確定した注文と、失敗・途中で打ち切り・結果なしの注文。受付で
  確認待ちに止めた注文（取引先が分からない等）は除く（人が直してから読取へ進むため、読取の力を
  測る分母に入れない）。報告には、組のすべての注文を分母にした「通し（取り込みから、すべての
  注文）」の値も並べ、除いた注文の数も出す。
- 紙に印字されていない項目は採点から除き、「印字なし」として別に数える: `code_printed` が false の
  行の品番、`no_price_column` の書式の単価。照合はすべての行で採点する。
- 印字なしの項目に値を出したもの（品番の欄が空の行の品番、単価の欄が無いのに出した単価）は、
  「紙に無い値を出した」として項目ごとに件数を出す（正解率には入れない）。
- 比べ方（読めなかった値・空は誤り）:

  | 項目 | 比べ方 | 同じとみなすもの | 別とみなすもの |
  |---|---|---|---|
  | 品名・単位 | `normalize_name`（NFKC・英字は大文字・空白を1つにまとめて前後を除く）の後、`×` を `X`、ハイフンの仲間（‐ ‑ ‒ – — ― −）を `-` にそろえて一致 | 全角と半角（`Ｍ８ｘ３０` と `M8x30`）、英字の大小、空白の数、ハイフンの仲間、`×` と `x`（`×` を `X` にそろえる。判断 S6） | 長音 `ー` と `-`（品名では文字）、略称と元の名前 |
  | 取引先コード・注文番号・品番 | `normalize_code`（NFKC・英字は大文字・空白をすべて除く・長音を含むハイフンの仲間を `-`）の後の一致 | 全角と半角、空白の有無（`C001 / 8BF799` と `C001/8BF799`）、`ー` と `-` | 区切りの種類の違い（`/` と `-`）、`No.` などの付け足し |
  | 数量・単価 | 整数の一致 | | |
  | 希望納期 | 日付の一致（年の補い方の誤りは誤り） | | |

**行の対応づけ**: 順を保つ動的計画法（`score.align`）。正解の行と読んだ行の組ごとに、正規化した
品名（上の品名の比べ方）の類似度 = 1 − 編集距離 / 長いほうの長さ を求め、類似度が
**0.5 未満の組は対応づけない**（`ALIGN_MIN_SIMILARITY`）。順を保ったまま、対応づけた組の類似度の
合計が最大になる対応を選ぶ。合計が同じなら、前から順に「対応づける → 正解の行を飛ばす → 読んだ行を
飛ばす」の順で選ぶ（同じ入力なら必ず同じ結果）。Hungarian 法にしなかったのは、注文書の行の順は
読取でも変わらないので、順を保つほうが似た品名（M8x30 と M8x35）の取り違えが起きにくいため。
品名が空で返った行（読めなかった）は類似度が 0 なので、必ず「読み落とした正解の行」と「余分な行」の
両方になる（数量や品番が合っていても）。

- 対応の付かなかった正解の行（読み落とし）の項目は、すべて誤り。
- 対応の付かなかった読んだ行は「余分な行」として別に数える（抽出正解率の分母には入れない。
  無修正承認の見込みでは誤り扱い）。

**品番照合の正解率**: 正解の行ごとに、上位1件 = 照合が決めた品番（決めていなければ候補の1位）が
正解の品番か、上位3件以内 = 決めた品番と候補の上位3件のどれかが正解か。読み落とした行は誤り。

- 達成目標の分母（判断 S5）: 照合が確定した注文の行と、失敗・途中で打ち切り・結果なしの注文の
  すべての行。照合の前（受付・読取）で確認待ちに止めた注文の行は除く（人が直してから照合へ進むため）。
- 報告には、組のすべての行を分母にした「通し（取り込みから、すべての注文）」の値も並べる（照合まで
  進まなかった行は誤り）。除いた注文と行の数、目標の分母のうち品番の印字あり・なしの別も出す。
- 取引先ごと・書式ごと・ゆらぎごとの内訳も、抽出・照合とも目標と同じ分母。

**流れ**: 最終承認待ち（`awaiting_approval`）まで進んだ注文の割合、止まった段階と状態、止まった理由
（理由の型ごとの注文の数）。`failed`・途中で打ち切り（`incomplete`）・結果なし（results.jsonl に
無い）の注文は、その注文の項目と品番をすべて誤りとして数え、一覧に出す（`failed` は段階と例外の型）。

**無修正承認率の見込み**: 最終承認待ちまで進み、見出し・明細の全項目（印字なしを除く）と品番
（上位1件）が正解と一致し、余分な行の無い注文の割合（人の承認は流さないので見込み）。

**確認の基準の当たり具合**: 止まった理由は係が書く日本語の文なので、`score.py` の `REASON_RULES`
（理由の型ごとに正規表現・指す項目・種類。係のモジュールの文の断片も持つ）で（見出し / N行目、項目）に
読み替える。テスト `test_reason_table_covers_every_clerk_reason` が係のモジュール（受付・読取・照合・
在庫係）の文字列を読み、表に無い理由の文があれば落ちる（係が理由を足したら、表に1行足す）。

- 理由の N行目は読んだ行の番号。行の対応づけで正解の行に読み替える。余分な行への指摘は当たり。
- 見逃しの少なさ = 知らされた誤り / 誤り。数えるのは、その項目を出す段階が確定した注文の誤りだけ
  （取引先は受付、見出し・明細は読取、品番は照合。止まった注文では後の段階は動かないため）。届かな
  かった段階の誤りは「数えない誤り」として件数だけ出す。失敗・打ち切り・結果なしの注文は外す。
- 当たりの割合 = 誤りのあった指摘 / 指摘。「明細を読み取れませんでした」は明細すべての項目を指す。
  書類の種類・複数の注文への指摘は、組がすべて注文書1件なので外れ。
- 在庫・設定の理由（在庫が足りない・在庫情報なし・製作が間に合わない・製作日数なし・品番マスタが空）は
  業務の止まりで誤りではないので、当たり具合に入れず別に数える。印字の無い項目への指摘も別に数える
  （値を出していなければ「印字の無い項目への指摘」、出していれば「紙に無い値を出した項目への指摘」。
  例: 単価の欄の無い書式で単価を出し、照合が「単価が品番マスタと違う」と止めたものは後者）。
- 誤りのまま最終承認待ちまで進んだ項目の数も出す。

**処理時間**: 取り込みを始めてから止まるまでの実時間（`elapsed_ms`）の平均・中央値・90%点
（最も近い順位: 小さい順に ceil(0.9 n) 番目）と、段階ごとの確定した試行の平均。

**費用**: `stage_runs` に記録されたトークン数 × `prices.json` の単価、と品番マスタの埋め込み1回
（`run.json` の `master_embedding`）。runner は失敗した試行（`error` のある試行）に model もトークン
数も書かないので、AI の段階のその試行は費用に入らない。報告には「トークン数の記録が無い失敗した
試行: N（費用に含まれない。実際より少ない可能性）」と件数を出す（失敗した呼び出しも Vertex AI では
課金されうる。記録するのは後の段の課題）。単価は記録されたモデルの名前で引き、
単価表に無ければその段階の設定のモデル（`run.json` の `models`）で引く（応答のモデル名が版付きの
ことがあるため）。単価が無い・確かめていない、またはトークン数が null の試行がある段階は「不明」、
合計も「不明」。
