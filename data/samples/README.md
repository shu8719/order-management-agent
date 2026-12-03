# data/samples — 見本のデータ

動作確認（`infra/deploy/smoke.sh`）と手元での試しに使う、架空の会社・品目のデータ。
実在の会社名・人名は使わない。

| ファイル | 中身 |
| --- | --- |
| `customers.csv` | 取引先マスタ（3社。`C001` 架空機械株式会社 など） |
| `products.csv` | 品番マスタ（5品目。在庫品3・受注生産品2） |
| `order-sample-01.pdf` | 見本の注文書（A4・1ページ・画像の PDF）。取引先 `C001` 架空機械株式会社、注文番号 `KK-2026-1203-01`、希望納期 2026年12月18日、明細3行（`P-1001` 200本・`P-2001` 50個・`P-3001` 20個） |
| `make_sample_order.py` | `order-sample-01.pdf` を作るスクリプト |

マスタの入れ方は `infra/deploy/README.md`（`load_masters.sh`）。`smoke.sh` は、受付が取引先を特定
できるよう、smoke 用の admin の会社にこの2つの CSV が入っていることを前提にする。

## 見本の注文書を作り直す

```bash
uv run --project services/backend python data/samples/make_sample_order.py \
    --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc" --out data/samples/order-sample-01.pdf
```

- `--font` は日本語の出る `.ttf`・`.ttc` なら何でもよい（macOS の例を上に書いた）。フォントは commit しない。
- スキャンした書類と同じく、ページ全体を 200dpi のグレーの画像にした PDF を作る（文字の層は無い）。
- 内容（取引先・明細）を変えたら、`smoke.sh` の `SAMPLE_LINES`（明細の行数）と上の表を合わせる。
