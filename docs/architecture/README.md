# 構成図（アーキテクチャ）

![受発注AIの構成図](architecture.png)

暗い背景用: [architecture-dark.png](architecture-dark.png)。元の図（ロゴとフォントを埋め込んだ1枚の HTML。外部への読み込みなし）: [architecture.html](architecture.html)。

## 図の読み方

- **青い線**は注文の処理の流れ: 利用者（ブラウザ）→ Firebase Hosting（React 19 + Vite の画面）→ `/api`（Hosting から Cloud Run の `api` へ中継）→ Cloud Tasks（キュー `pipeline`）→ Cloud Run の `worker`（AIの係を1段ずつ実行）→ Vertex AI（Gemini 3.5 Flash・Gemini 3.1 Flash-Lite・gemini-embedding-001）。
- **灰色の線**はそのほかの接続:
  - Firebase Authentication（招待制）でログインする。
  - `api` は注文書の原本を Cloud Storage に保存する。
  - Cloud Scheduler が毎分 `worker` の `/internal/sweep`（見回り）を呼ぶ。
  - `api` と `worker` は Cloud SQL for PostgreSQL + pgvector（注文・明細・在庫・品番マスタの正本）を読み書きし、Firestore（画面に出す状態の写し）に書き込む。
  - ブラウザは Firestore を購読して、係の状態をリアルタイムに表示する。
- 灰色の枠は `asia-northeast1`（東京）に置くもの。Firebase Hosting・Authentication はリージョンを持たない。Vertex AI は Gemini を `global`、埋め込みを `asia-northeast1` で呼ぶので、枠の外に置いている。
- 名前は [infra/deploy/README.md](../../infra/deploy/README.md) の「置かれるもの」に合わせている。

## 作り方とライセンス

- [caru-ini/stack-diagram](https://github.com/caru-ini/stack-diagram)（MIT License）の skill で作った。PNG は `architecture.html` をヘッドレス Chromium で撮ったもの（明るい背景と暗い背景の2枚）。直すときは `architecture.html` の配置（`left`・`top`）と線（SVG の `path`）を書き換え、撮り直す。
- `architecture.html` に埋め込んだフォント Geist・JetBrains Mono は SIL Open Font License 1.1。
- ロゴの出どころ: Firebase と Google Cloud のマークは [svgl](https://svgl.app)、Cloud Run・Cloud Storage・Cloud SQL・Vertex AI と、Cloud Tasks・Cloud Scheduler（Developer Tools）・Firestore（Databases）の分類のアイコンは Google の [Google Cloud product icons](https://cloud.google.com/icons)。利用者のアイコンは stack-diagram 付属の汎用の絵。
- ロゴはそれぞれの持ち主の商標。Google Cloud のアイコンは図と文書での利用として使っており、アイコンの単体のファイルはリポジトリに置いていない。
