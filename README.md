# 受発注AI（Agent Office）

取引先から届く注文書（PDF・画像）を、AIの係が受け付けて、読んで、品番を当てて、在庫を確かめて、回答を下書きするシステムです。人（課長）は、AIが止めた注文と最終承認だけを確かめます。確定した注文は、販売管理システムに取り込める CSV で出力できます。

中小製造業の受注業務を想定しています。注文書を見て販売管理システムに打ち込む手作業を減らしつつ、**注文の確定は必ず人が行う**ことを守ります。

**公開先**: https://order-management-agent-26.web.app/

> ログインは招待制です（自分で登録する入口はありません）。使ってみたい場合は、リポジトリの管理者に招待を依頼してください。公開先のデータはすべて架空のものです。

![AIオフィス](apps/web/docs/step-2/screenshot-light.png)

## 何をするシステムか

注文書が1枚届くと、5つのAIの係が順に仕事をします。画面の「AIオフィス」では、各係が今何をしているかがリアルタイムに分かります。

| 係 | 仕事 |
| --- | --- |
| 受付係 | 書類が注文書か（見積依頼・変更・取消ではないか）を見分け、取引先を特定する |
| 読取係 | 画像の傾き・かすれを補正し、注文番号・希望納期・明細（品名・品番・数量・単位・単価）を読み取る。項目ごとに確信度を付ける |
| 照合係 | 品名・品番を品番マスタと照らし合わせる（完全一致 → 表記ゆれをそろえて一致 → ベクトル検索）。決めきれなければ候補を3件まで示す |
| 在庫係 | 在庫品は在庫が足りれば仮に引き当てる。受注生産品は製作日数（営業日）から納期の案を出す |
| 回答係 | 受注確認・納期回答の文面を下書きする |
| 課長（人） | AIが止めた注文を確かめて直し、最後に承認する。承認したときだけ注文が確定する |

各係は、確信度が低い・品番を決めきれない・数量がいつもと大きく違う・在庫が足りない、といったときに注文を止めて、理由を係の言葉で人に知らせます。問題のない注文は、まとめて承認できます。

![注文の確認](apps/web/docs/live/16-review-allocation-stock.png)

## 主な機能

- 注文書のアップロード（PDF・PNG・JPEG・TIFF、20MB・30ページまで）。同じ原本の二重取り込みを防ぐ
- AIオフィス（係の状態・確認待ち・活動ログ・本日の数字をリアルタイムに表示）
- 確認待ちの一覧と、原本と読み取り結果を並べた確認画面（修正・承認・差し戻し・再実行）
- 修正の内容に応じて、必要な係からやり直す（例: 数量を直したら在庫係から）。同時に2人が直したら後の操作を断る
- 注文一覧（状態・期間・注文番号・取引先・品名で検索）
- CSV 出力（Shift_JIS・UTF-8。列の並びは会社ごとに設定。出力した時点の内容で固定し、何度でも同じ内容を返す）
- 品番マスタ・取引先・在庫の閲覧と編集（在庫の仮引当数・入荷予定も表示）
- 設定（確認の基準、CSV の列、在庫を管理するか）と利用者の招待・停止（管理者・受注担当・閲覧者の3つの役割）
- 在庫表（CSV・xlsx）の取り込み: 列の対応を自動で探し、差分を人が確かめてから反映する。反映のとき、選んだ CSV 出力の注文の仮引当を片付ける（段5）
- 確信度が高いのに読み誤ったものへの守り: 取引先ごとの注文番号の形・重複・単価の列の読み落としを過去の確定した注文と比べて知らせる。同じ品名の品番は候補の上位に並べる（段5）
- 複数の会社が1つのシステムを使っても、他社のデータは見えない（DB の行単位の制御・Firestore のルール・API の3か所で分ける）

## 精度（ダミー注文書での評価）

架空の取引先10社分の書式で作ったダミー注文書で、本物の Gemini を使って測りました（[評価の報告](data/eval/reports/)）。

| 指標 | 目標 | 基準線（50枚） | 改良後（50枚） | 別の組（20枚） |
| --- | --- | --- | --- | --- |
| 項目単位の抽出正解率 | 90%以上 | 98.6% | 99.8% | 99.7% |
| 品番照合の正解率（上位3件以内） | 95%以上 | 98.2% | 100% | 100% |

評価の注文書は、同じ生成器で作った活字の注文書です。手書きや実物のスキャンは含みません（[この数字が含まないもの](data/eval/README.md)）。同じ手順でいつでも測り直せます。

## 仕組み

```
利用者（ブラウザ）
   │  React の画面（Firebase Hosting）  ←── Firestore の購読（係の状態をリアルタイムに表示）
   │  /api（Hosting から Cloud Run へ中継）
   ▼
API（Cloud Run: api, FastAPI）── 原本を Cloud Storage に保存し、処理を Cloud Tasks に登録
   │
   ▼
処理本体（Cloud Run: worker）── 係を1段ずつ実行
   ├─ Vertex AI（Gemini 3.5 Flash・3.1 Flash-Lite、gemini-embedding-001）
   ├─ Cloud SQL for PostgreSQL + pgvector（注文・明細・在庫・品番マスタの正本）
   └─ Firestore（画面に出す状態の写し）
```

- 正本は Cloud SQL にだけ置き、Firestore は表示用の写しです。
- AIを呼んでいる間は DB のトランザクションを握らず、結果は「まだ同じ段階を担当しているか」を確かめてから書き込みます。処理の途中で落ちても、同じ注文が二重に進んだり止まったままになったりしないようにしています（送信待ちの表と、1分ごとの見回り）。
- 在庫の仮引当は、在庫の行をロックしてから行い、在庫数を超えないことを確かめます。

## 技術

| 領域 | 使っているもの |
| --- | --- |
| 画面 | React 19 + TypeScript + Vite、React Router、Motion for React、Firebase JS SDK |
| API・処理 | Python 3.13、FastAPI、SQLAlchemy 2、Alembic、Cloud Run、Cloud Tasks、Cloud Scheduler |
| AI | Vertex AI（Gemini 3.5 Flash・Gemini 3.1 Flash-Lite・gemini-embedding-001）、OpenCV（前処理） |
| データ | Cloud SQL for PostgreSQL + pgvector、Firestore、Cloud Storage |
| 認証・配信 | Firebase Authentication（招待制）、Firebase Hosting |
| 検査 | pytest + testcontainers、ruff、pyright（strict）、Vitest、Playwright、Firestore ルールのテスト |

## リポジトリの構成

```
apps/web/          画面（React）
services/backend/  API と処理本体（Python。api と worker は同じパッケージ）
contract/          画面と API の共通の型（OpenAPI・Firestore の文書）
infra/             Firestore のルール、デプロイの手順とスクリプト
data/samples/      見本の取引先・品番・在庫（架空）
data/dummy/        ダミー注文書の生成（正解データ付き）
data/eval/         精度の評価（評価の組・実行・採点・報告）
docs/              設計書、実装計画、持ち越しの一覧
```

## 手元で動かす

必要なもの: Node.js 26、pnpm 12、Python 3.13、uv、Docker。

```sh
# 1. Auth・Firestore のエミュレータ（リポジトリの根で）
./infra/firestore/node_modules/.bin/firebase emulators:start --project demo-juhacchu --only auth,firestore

# 2. DB と backend（services/backend で）
docker compose up -d postgres
uv run python scripts/dev.py setup   # 初回だけ: DB ユーザー・拡張・マイグレーション
uv run python scripts/dev.py seed    # 初回だけ: 開発用の会社・見本のマスタ・利用者3人
uv run python scripts/dev.py         # api :8000 / worker :8001 / 見回り

# 3. 画面（apps/web で）
pnpm dev:local                       # http://localhost:4310
```

手元では、AIは決まった応答を返します（費用はかかりません）。ログインは `sato@example.com`（受注担当）・`suzuki@example.com`（管理者）・`takahashi@example.com`（閲覧者）、パスワードは `password123` です（手元専用）。詳しくは [apps/web/docs/live.md](apps/web/docs/live.md) と [services/backend/AGENTS.md](services/backend/AGENTS.md) を見てください。

検査はリポジトリの根でまとめて流せます。

```sh
make check
```

## ドキュメント

- [設計書](docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md)（目的・ゴール・処理の流れ・データ・API・画面。17章に各段で決めたこと）
- [見た目の設計書](docs/superpowers/specs/2026-12-01-ui-visual-design.md)
- [実装計画](docs/superpowers/plans/)（段0〜5）
- [デプロイの手順](infra/deploy/README.md)
- [精度の評価](data/eval/README.md)
- [持ち越しの一覧](docs/backend/carry-over.md)（次の段で扱うこと）

## これから

- チャレンジ目標: 人が直した品名を取引先ごとに覚えて照合に使う、メールで届いた注文書の自動取り込み、ローカル LLM との比較、在庫表の写真の取り込み

## ライセンス

MIT（[LICENSE](LICENSE)）。画面の開発の仕組みの一部は、MIT ライセンスのハーネスを元にしています。AI オフィスのドット絵は、pixel-agents（MIT）の素材から組み立て、その人物の絵のもとは Metro City by JIK-A-4（CC0）です。どちらも著作権表示と許諾文は LICENSE に残し、画面にも [許諾文](apps/web/public/licenses/pixel-agents.txt) へのリンクを出しています。
