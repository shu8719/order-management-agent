# ダミー注文書の生成

架空の注文書（スキャン相当の画像 PDF）と、評価用の正解 JSON を作る。取引先・品目は `data/samples/customers.csv`・`products.csv`（架空）を実行時に読む。会社名・人名・住所は実在のものを使わない。電話は `0000` を含む番号、メールは `.example.com`。

## N 枚つくる

```
uv run --project services/backend python data/dummy/generate.py \
    --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc" \
    --count 50 --seed 1 --out data/dummy/out --issue-from 2026-12-04
```

- `--font` は日本語の出る `.ttf`/`.ttc`（commit しない）。
- `--hand-font <path>` を足すと、数量を手書き風の書体で描くゆらぎが入る（無ければ省く）。例: `/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf`（英数字のみ）。
- `--template grid|plain|right` で書式を1つに固定できる（省くと混ぜる）。
- `--issue-from YYYY-MM-DD` は発行日の起点。発行日はそこから40日の幅に散る。省くと日本時間の今日（希望納期が、上げた日より前にならない）。
- 同じ `--seed` と `--issue-from` なら、正解 JSON も PDF もバイト単位まで同じ物ができる（評価の組を作り直すときは `--issue-from` も同じ値を渡す）。i 枚目は `--count` に依らない。
- 注文番号に seed から決まる短い印（例 `C005-20261210-6DD28E-001`）が入る。**アップロードの組ごとに `--seed` を変える**こと（同じ seed の物を2回上げると、同じ注文番号が重なる）。
- `data/dummy/out/` は commit しない。見本は `data/dummy/examples/` に3枚だけ置いた。

出力は `order-0001.pdf` と `order-0001.json` の組。

## 書式とゆらぎ

書式は `grid`（表の罫線あり）・`plain`（罫線なし）・`right`（明細が右寄せの縦長）。明細は1〜12行、1〜3ページ。

ゆらぎは、傾き（±4°以内）、かすれ・ノイズ・ぼかし、解像度（150〜300dpi）、品番が空の行、品名の表記ゆれ（全角、略称、型番の区切り）、手書き風の数量、年の無い日付。掛かったものは JSON の `variations` に残る。

## 書式を足す（班のリサーチ担当向け）

`templates.py` の末尾に、関数を1つ足すだけでよい。

```python
@register("my_layout")
def my_layout(ctx: Ctx, order: Order) -> list[Image.Image]:
    # order.lines の各行（PrintedLine）を描く。1ページ1枚、モード "L" の画像を返す。
    ...
```

- `ctx.mm(…)` で mm から画素へ、`ctx.font(pt)` で書体を得る（解像度・フォントは生成側が決める）。
- 明細が多いときは `paginate(order.lines, 1ページの行数)` で分ける（12行でも3ページに収める）。
- `_header` と `_footer` は共通の部品として使える。
- 傾きやノイズは生成側が後から掛ける。関数の中では気にしない。
- 足したら `--template my_layout --count 3` で確かめ、`uv run pytest tests/test_dummy_generator.py`（`services/backend`）を通す。

## 正解 JSON の使い方（段4の評価）

```json
{"file": "order-0001.pdf", "customer_code": "C005", "order_number": "C005-20261210-6DD28E-001",
 "issue_date": "2026-12-10", "requested_date": "2027-01-02",
 "lines": [{"line_no": 1, "product_code": "P-1004", "raw_name": "皿ネジ M5x20",
            "quantity": 50, "unit": "本", "unit_price": 9, "code_printed": true}],
 "variations": ["name_abbrev", "date_no_year", "template:grid", "dpi:300", "skew:+0.3"]}
```

- `product_code` は、紙の品番欄が空でも**本当のマスタの品番**。`code_printed` はその行の品番欄に印字があったか（`false` なら欄は空）。`raw_name` は紙に**印字された**品名（表記ゆれ後）。
- 項目単位の抽出正解率: 抽出結果の `raw_name`・`quantity`・`unit`・`unit_price`・`requested_date`・`order_number` を行ごとに比べる。
- 品番照合の正解率（上位1件・上位3件）: 抽出した `raw_name`（と品番欄）から照合した候補を `product_code` と比べる。
- `variations` ごとに正解率を分けて集計すると、どのゆらぎに弱いかが分かる（例: `code_printed` が `false` の行だけ、`name_fullwidth` の注文だけ）。
- `issue_date`（YYYY-MM-DD）は紙の発行日。評価では、これを受け取った日として扱う。
- `requested_date` は ISO 形式の本当の日付で、生成器は常に `requested_date` ≥ `issue_date` にする。紙に年が無い（`date_no_year`）ときの正しい読み方は、「受け取った日（= `issue_date`）以降の、最も近いその月日」（読取の指示と同じ規則）。年をまたぐこともある（例: 12月10日発行で「1月2日」は翌年）。
