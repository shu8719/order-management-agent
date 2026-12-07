# 受発注AI（Agent Office）

取引先から届く注文書（PDF・画像）を、AIの係が受け付けて、読んで、品番を当てて、在庫を確かめて、回答を下書きするシステムです。人（課長）は、AIが止めた注文と最終承認だけを確かめます。確定した注文は、販売管理システムに取り込める CSV で出力できます。

中小製造業の受注業務を想定しています。注文書を見て販売管理システムに打ち込む手作業を減らしつつ、**注文の確定は必ず人が行う**ことを守ります。

**公開先**: https://order-management-agent-26.web.app/

> ログインは招待制です（自分で登録する入口はありません）。使ってみたい場合は、リポジトリの管理者に招待を依頼してください。公開先のデータはすべて架空のものです。

![AIオフィス](apps/web/docs/step-7/screenshot-light.png)

## 何をするシステムか

注文書が1枚届くと、5つのAIの係が順に仕事をします。ホーム画面の「AIオフィス」は、係たちが働くドット絵の事務所です。6つの机をくっつけた島に、係5人と課長が向かい合って座っています。注文書（紙）は ①受付係 → ②読取係 → ③照合係 → ④在庫係 → ⑤回答係 → ⑥課長 の順に、島を時計回りに渡っていきます。各係が今何をしているかも、吹き出しでリアルタイムに分かります。

![紙が島を回る様子](apps/web/docs/step-7/office-demo.gif)

| 係         | 仕事                                                                                                                          |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------- |
| 受付係     | 書類が注文書か（見積依頼・変更・取消ではないか）を見分け、取引先を特定する                                                    |
| 読取係     | 画像の傾き・かすれを補正し、注文番号・希望納期・明細（品名・品番・数量・単位・単価）を読み取る。項目ごとに確信度を付ける      |
| 照合係     | 品名・品番を品番マスタと照らし合わせる（完全一致 → 表記ゆれをそろえて一致 → ベクトル検索）。決めきれなければ候補を3件まで示す |
| 在庫係     | 在庫品は在庫が足りれば仮に引き当てる。受注生産品は製作日数（営業日）から納期の案を出す                                        |
| 回答係     | 受注確認・納期回答の文面を下書きする                                                                                          |
| 課長（人） | AIが止めた注文を確かめて直し、最後に承認する。承認したときだけ注文が確定する                                                  |

各係は、確信度が低い・品番を決めきれない・数量がいつもと大きく違う・在庫が足りない、といったときに注文を止めて、理由を係の言葉で人に知らせます。確信度が高くても読み誤りが疑われるとき（注文番号の形がその取引先のいつもの形と違う、同じ注文番号がすでにある、いつもある単価が読めない）も止めます。問題のない注文は、まとめて承認できます。

![注文の確認](apps/web/docs/step-7/review-light.png)

## 主な機能

- **注文書のアップロード**: PDF・PNG・JPEG・TIFF、20MB・30ページまで。同じ原本の二重取り込みを防ぐ
- **AIオフィス**:
  - 係の吹き出しに、処理の順番（1〜6）、状態（作業中・確認待ち・完了・待機。色とアイコンと文字で示す）と今の仕事を出す。机の継ぎ目には流れの矢印がある
  - 紙は、係の間で実際に受け渡しがあったときだけ、受付番号を付けて隣の机へ移る
  - 右上の II のボタンで動きを止められ、OS の「視差効果を減らす」の設定にも従う
  - 上に本日の数字、部屋の右に確認待ちの一覧（部屋の高さの中でスクロール）、部屋の下に活動ログ（1件1行で約6行、古いものは中でスクロール）を出す。件数が増えてもページは縦に伸びない
  - ダークでは夜の事務所になり、狭い画面では係ごとのカードの縦並びになる（スマホでは確認待ちが一番上）
  - 読み上げソフトでは係の状態をリストとして読み、確認待ちが増えたときだけ知らせる
- **確認画面**: 確認待ちの一覧と、原本と読み取り結果を並べた確認画面がある。修正・承認・差し戻し・再実行ができる
- **やり直し**: 修正の内容に応じて、必要な係からやり直す（例: 数量を直したら在庫係から、単位を直したら照合係から）。同時に2人が直したら後の操作を断る
- **注文一覧**: 状態・期間・注文番号・取引先・品名で検索できる
- **CSV 出力**: Shift_JIS・UTF-8。列の並びは会社ごとに設定する。出力した時点の内容で固定し、何度でも同じ内容を返す
- **品番マスタ・取引先・在庫**: 閲覧と編集ができ、在庫の仮引当数と入荷予定も出す
- **在庫表の取り込み**: CSV・xlsx を取り込み、今の在庫との差分を人が確かめてから反映する。反映のとき、選んだ CSV 出力の注文の仮引当を片付ける
- **設定と利用者**: 確認の基準、CSV の列、在庫を管理するか、在庫表の列の対応を設定する。利用者の招待・停止ができ、役割は管理者・受注担当・閲覧者の3つ
- **他社のデータを分ける**: 複数の会社が1つのシステムを使っても、他社のデータは見えない。DB の行単位の制御・Firestore のルール・API の3か所で分けている

画面の色は、ドット絵の素材と同じ16色のパレット（SWEETIE 16）だけから取っています。黄色とオレンジは「確認待ち」の意味にだけ使います。ライトとダークの両方で、文字と背景のコントラスト比を自動の検査で確かめています。

| ダーク（夜の事務所）                                                                        | スマホ                                                                                                     |
| ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| <img src="apps/web/docs/step-7/screenshot-dark.png" alt="AIオフィス（ダーク）" width="560"> | <img src="apps/web/docs/step-7/office-phone-cards.png" alt="AIオフィス（スマホ・係のカード）" width="220"> |

## 精度（ダミー注文書での評価）

架空の取引先10社分の書式で作ったダミー注文書で、本物の Gemini を使って測りました（[評価の報告](data/eval/reports/)）。

| 指標                            | 目標    | 基準線（50枚） | 改良後（50枚） | 別の組（20枚） |
| ------------------------------- | ------- | -------------- | -------------- | -------------- |
| 項目単位の抽出正解率            | 90%以上 | 98.6%          | 99.8%          | 99.7%          |
| 品番照合の正解率（上位3件以内） | 95%以上 | 98.2%          | 100%           | 100%           |

評価の注文書は、同じ生成器で作った活字の注文書です。手書きや実物のスキャンは含みません（[この数字が含まないもの](data/eval/README.md)）。同じ手順でいつでも測り直せます。

読み誤りへの守り（注文番号の形など）は、記録した評価の結果に当てて試算しました。正しく読めた68件はどれも止めず、注文番号の読み誤り2件はどちらも止めました。ただ、読み誤りの事例が少ないので、効き目はまだ確かとは言えません（[試算の報告](data/eval/reports/2026-12-04-guards.md)）。

## 仕組み

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/architecture-dark.png">
  <img src="docs/architecture/architecture.png" alt="構成図: 利用者のブラウザは Firebase Hosting の React の画面に HTTPS でつながり、Firebase Authentication でログインする。画面の /api は Cloud Run の api（FastAPI）へ中継され、api は原本を Cloud Storage に保存し、処理を Cloud Tasks に登録する。Cloud Tasks は Cloud Run の worker を呼び、worker は Vertex AI の Gemini で係を1段ずつ実行する。api と worker は Cloud SQL（PostgreSQL + pgvector、正本）を読み書きし、Firestore（画面用の写し）に書き込む。ブラウザは Firestore を購読してリアルタイムに表示する。Cloud Scheduler が毎分 worker の見回りを呼ぶ" width="100%">
</picture>

青い線が注文の処理の流れ、灰色の線がそのほかの接続です（[図の読み方](docs/architecture/README.md)）。図は [stack-diagram](https://github.com/caru-ini/stack-diagram)（MIT）で作りました。

- 正本は Cloud SQL にだけ置き、Firestore は表示用の写しです。
- AIを呼んでいる間は DB のトランザクションを握りません。結果は「まだ同じ段階を担当しているか」を確かめてから書き込みます。送信待ちの表と1分ごとの見回りがあるので、処理の途中で落ちても、同じ注文が二重に進んだり、止まったままになったりしません。
- 在庫の仮引当は、在庫の行をロックしてから行い、在庫数を超えないことを確かめます。在庫表の取り込みも同じ順でロックするので、在庫係と同時に動いても行き詰まりません。
- AIオフィスの絵は、`tools/pixel-office/` のスクリプトで組み立てます。部屋の奥・人・部屋の手前を別々の画像にして画面で重ねるので、人だけをタイピングさせたり、カードに顔だけを出したりできます。座標は `layout.json` の1か所で持ちます。重ねた部屋が承認した見本の絵と1ピクセルも違わないことを、ブラウザのテストで確かめています。

## 技術

| 領域       | 使っているもの                                                                                                                             |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 画面       | React 19 + TypeScript + Vite、React Router、Motion for React、Firebase JS SDK、CSS の Cascade Layers と2層のデザイントークン               |
| API・処理  | Python 3.13、FastAPI、SQLAlchemy 2、Alembic、Cloud Run、Cloud Tasks、Cloud Scheduler                                                       |
| AI         | Vertex AI（Gemini 3.5 Flash・Gemini 3.1 Flash-Lite・gemini-embedding-001）、OpenCV（前処理）                                               |
| データ     | Cloud SQL for PostgreSQL + pgvector、Firestore、Cloud Storage                                                                              |
| 認証・配信 | Firebase Authentication（招待制）、Firebase Hosting                                                                                        |
| ドット絵   | pixel-agents の素材、Pillow（組み立てと16色への置き換え）                                                                                  |
| 検査       | pytest + testcontainers、ruff、pyright（strict）、Vitest、Playwright（画面の画素の比較とアクセシビリティを含む）、Firestore ルールのテスト |

## リポジトリの構成

```
apps/web/            画面（React）
services/backend/    API と処理本体（Python。api と worker は同じパッケージ）
contract/            画面と API の共通の型（OpenAPI・Firestore の文書）
infra/               Firestore のルール、デプロイの手順とスクリプト
tools/pixel-office/  AIオフィスのドット絵の組み立て（元の素材・ライセンス・スクリプト）
data/samples/        見本の取引先・品番・在庫・入荷予定（架空）
data/dummy/          ダミー注文書の生成（正解データ付き）
data/eval/           精度の評価（評価の組・実行・採点・報告）
docs/                設計書、実装計画、持ち越しの一覧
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

手元では、AIは決まった応答を返します（費用はかかりません）。ログインは `sato@example.com`（受注担当）・`suzuki@example.com`（管理者）・`takahashi@example.com`（閲覧者）で、パスワードは `password123` です（手元専用）。詳しくは [apps/web/docs/live.md](apps/web/docs/live.md) と [services/backend/AGENTS.md](services/backend/AGENTS.md) を見てください。

試しに流す注文書は、ダミー注文書の生成器で作れます（[data/dummy/README.md](data/dummy/README.md)）。上げる組ごとに `--seed` を変えてください。同じ seed の物を2回上げると、注文番号が重なって止まります。

検査はリポジトリの根でまとめて流せます。

```sh
make check
```

AIオフィスの絵を作り直したときは、次を流して、16色だけを使っていることと、作り直し忘れが無いことを確かめます。

```sh
uv run --with pillow python -I tools/pixel-office/build.py --check
```

## ドキュメント

- [設計書](docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md)（目的・ゴール・処理の流れ・データ・API・画面。17章に各段で決めたこと）
- [見た目の設計書](docs/superpowers/specs/2026-12-01-ui-visual-design.md)と[画面の仕様](apps/web/docs/spec/ui-spec.md)
- [実装計画](docs/superpowers/plans/)（段0〜5と、ドット絵のAIオフィス）
- [デプロイの手順](infra/deploy/README.md)
- [精度の評価](data/eval/README.md)
- [持ち越しの一覧](docs/backend/carry-over.md)（次の段で扱うこと）

## これから

チャレンジ目標の候補:

- 人が直した品名を、取引先ごとに覚えて照合に使う
- メールで届いた注文書を自動で取り込む
- ローカル LLM と比べる
- 在庫表の写真を取り込む

## ライセンス

MIT です（[LICENSE](LICENSE)）。

- 画面の開発の仕組みの一部は、MIT ライセンスのハーネス（react-css-agent-harness）を元にしています。
- AIオフィスのドット絵は、[pixel-agents](https://github.com/pixel-agents-hq/pixel-agents)（MIT、© 2026 Pablo De Lucca）の素材から組み立てています。その人物の絵のもとは、JIK-A-4 の「Metro City」（CC0）です。
- これらの著作権表示と許諾文は LICENSE に残しています。許諾文の全文は、アプリにも同梱していて（`/licenses/pixel-agents.txt`、元は[このファイル](apps/web/public/licenses/pixel-agents.txt)）、画面にはクレジットを出していません。
