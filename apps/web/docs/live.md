# 本物版 (VITE_DATA_SOURCE=live)

本物版は、Firebase Auth でログインし、API (`openapi-fetch` と `contract/` の生成型) と Firestore の購読でデータを読む。架空データ版 (既定) と同じ `DataSource` を満たす (`src/app/shared/data/live-data-source.ts`)。単体テストと E2E は架空データ版で動かす。

## 環境変数

| 名前                              | 要否 | 例                      | 役割                                                                               |
| --------------------------------- | ---- | ----------------------- | ---------------------------------------------------------------------------------- |
| `VITE_DATA_SOURCE`                | 要   | `live`                  | 本物版を選ぶ (未指定・`fixture` は架空データ版)                                    |
| `VITE_API_BASE_URL`               | 任意 | `/api` (既定)           | backend の API。既定は同じ場所の `/api` で、dev server が手元の backend へ中継する |
| `VITE_FIREBASE_API_KEY`           | 要   | `demo-key`              | Firebase の Web API キー                                                           |
| `VITE_FIREBASE_PROJECT_ID`        | 要   | `demo-juhacchu`         | Firebase のプロジェクト                                                            |
| `VITE_FIREBASE_AUTH_DOMAIN`       | 任意 | `xxx.firebaseapp.com`   | Firebase Auth のドメイン                                                           |
| `VITE_FIREBASE_AUTH_EMULATOR_URL` | 任意 | `http://127.0.0.1:9099` | あれば Auth エミュレータにつなぐ                                                   |
| `VITE_FIRESTORE_EMULATOR_HOST`    | 任意 | `127.0.0.1:8080`        | あれば Firestore エミュレータにつなぐ                                              |

足りない必須の変数があると、起動時に名前を挙げて止まる (`select-data-source.ts`)。Firebase の SDK は本物版のときだけ別の chunk (`LiveApp`) で読み込むので、架空データ版の bundle は増えない。

backend の api は `/api` の下に置かれる (worker は根のまま)。`vite.config.ts` の `server.proxy` が、dev server の `/api` を `http://127.0.0.1:8000` (`scripts/dev.py` の api) へそのまま中継するので、ブラウザから見ると同じ場所になり、CORS の設定は要らない。

## 手元で通しを動かす

backend の手順は `services/backend/AGENTS.md` の「手元での動かし方」が正本。AI は決まった応答 (`JUHACCHU_LLM=canned`、既定) を使う。

```sh
# 1. リポジトリの根で、DB とエミュレータ (別の端末で) を立てる
docker compose up -d postgres
./infra/firestore/node_modules/.bin/firebase emulators:start --project demo-juhacchu --only auth,firestore

# 2. services/backend で、DB を整えて種をまき (初回。何度でも可)、api (:8000) と worker (:8001) を起動する
uv run python scripts/dev.py setup
uv run python scripts/dev.py seed     # 会社「大阪精機（開発用）」・取引先 3 社・品番 5 件・利用者 3 人
JUHACCHU_LLM=canned uv run python scripts/dev.py

# 3. apps/web で、本物版の dev server を立てる (http://localhost:4310)
pnpm dev:local
```

- ポートを変えるときは `WEB_PORT=4311 pnpm dev:local`。同じプロジェクトの Vite がほかのポートですでに動いているときは、Vite が重複を検出して止まるので、`WEB_PORT=4311 pnpm dev:local --bypass-lock` にする。
- ログイン: `sato@example.com` (受注担当)・`suzuki@example.com` (管理者)・`takahashi@example.com` (閲覧者)。パスワードはどれも `password123`。
- 確かめた流れ (2026-12-03、写しは `docs/live/`): 受注担当でログイン (`01`) → 注文書をアップロード (`02`) → AIオフィスで紙が受付係から課長の机へ移る (`03-paper-*`) → 確認待ち (`04`) → 注文の確認 (`05`) → 承認して確定 (`06`) → 注文一覧で `CSVを出力（確定 1件）` (`07`) → 出力してダウンロード (`08`)。閲覧者で設定を開くと値・取引先・利用者が見え、ログイン画面へ戻されない (`09`)。値のあった項目を空にすると承認を止める (`10`)。
- 決まった応答では、照合係・在庫係・回答係はまだ中身が無く (backend 段 2 の範囲外)、明細の品番は決まらないまま `最終承認待ち` になる。見本の注文書 (`services/backend/tests/fixtures/order.pdf`) は白紙なので、原本の画像も白い。同じファイルをもう一度送ると `この注文書はすでに受信しています` になる。

### backend なしで画面だけ確かめる

Auth と Firestore のエミュレータだけで、ログイン・Firestore の購読 (AIオフィスが再読み込みなしに変わる)・停止された利用者の締め出しを確かめられる。API を呼ぶ画面 (注文一覧・注文の確認・設定など) は読み込めない。

```sh
pnpm emulators:seed            # 利用者・members・注文の要約・本日の数字・活動ログ (backend の seed とは別の会社)
pnpm dev:local
pnpm emulators:seed receive    # 注文が 1 件届く (受付係が作業中、本日の受信が増える)
pnpm emulators:seed advance    # 進行中の注文を次の段階へ (紙が次の机へ移る)
pnpm emulators:seed stop sato  # 利用者を停止 (購読が断られ、ログイン画面へ戻る)
```

## 認証と API の扱い

- 役割と会社は ID トークンのカスタムクレーム `tenantId`・`role` (と、あれば `tenantName`) から読む。クレームが無ければログインさせない (`この利用者はまだ使えません…`)。
- API のリクエストには ID トークンを付ける (`authorized-fetch.ts`)。
  - `401` (本人と認められない) なら、`getIdToken(true)` で取り直して 1 回だけ再試行し、それでも `401` ならログアウトしてログイン画面 (`/login?next=…`) へ戻す。ログイン後は `next` の画面へ戻る。
  - `403` (役割が足りない) は、ログアウトも再試行もせず `ForbiddenError` を投げる。画面はその操作の場所に `この操作の権限がありません` を出す。
- Firestore の購読がルールで断られたら (停止された利用者など)、ログアウトする。
- 注文の操作 (承認・差し戻し・再実行) は、表示していた版番号を送る。`409` の `ConflictResponse.code` で分ける。`version_conflict` は `VersionConflictError` (`ほかの担当者が先に更新しました`)、`invalid_state` は `OrderStateError` (`この注文は今の状態では操作できません`)。承認の修正をサーバーが受け付けない `422` は `InvalidEditError` (承認だけ。差し戻し・再実行の `422` は `ApiError` のまま)。どれも最新の内容を読み直す。
- 承認の修正は、直した項目だけを送る。`null` を送るのは回答納期を消すとき (`reply_date: null`) だけ。値のあった項目 (取引先・注文番号・希望納期、明細の品番・数量・単位・品名) を空にしたら送らず、承認のボタンを止めて `{項目}を入力してください` を出す (backend はほかの項目の `null` を `422` で断る)。

## contract に入ったもの (backend 段 2)

- 注文一覧 (`GET /orders`): 1 回の問い合わせで、`items` (各行の `version`)・`total`・`page`・`page_size`・タブごとの件数 `counts` を読む。`status` はタブに入る status をカンマでつなぐ (「すべて」は送らない)。並び順は送らない (backend は受信の新しい順)。
- 注文の確認 (`GET /orders/{id}`): 受信日時 `received_at`・受信方法 `source`・確信度 `header_confidence` (注文番号・希望納期)・失敗の理由 `failure_reason`。
- 承認の修正: `LineEdit.reply_date` (回答納期)。
- CSV 出力 (`GET /exports`): まだ出していない件数 `pending_count` と過去の出力。`POST /exports` は出すものが無ければ `409 nothing_to_export` で、`NothingToExportError` (`出力する確定の注文はありません`) にして件数を読み直す。ほかの担当者の出力は注文の要約を変えないので、注文一覧は画面に戻ってきたとき (focus) にも件数を読み直す。
- 設定: `GET /settings`・`GET /customers`・`GET /products`・`GET /users` は閲覧者から読める。取引先は `code` を持つ。
- 利用者の停止・招待の失敗は `ErrorOut {code, message}`。停止の `last_admin` は `LastAdminError` (`最後の管理者は停止できません`)、招待の `conflict` と `upstream_failure` は `InviteError` (`このメールアドレスはすでに登録されています` / `招待を送れませんでした。しばらくしてからもう一度お試しください`)。

## まだ無いもの

本物版の画面は、次の値を持てない。架空データ版だけが持つ。

- 注文の確認: 候補の在庫数と推奨の印 (`MatchCandidate` に無い)、在庫が足りない明細の入荷予定と仮引当、取引先と受信日時の確信度。
- 品番マスタ・在庫: 仮引当数と入荷予定。在庫 (`GET /inventory`) と在庫の取り込み (`/inventory/imports`) は backend 段 3 まで `501` なので、品番マスタ・在庫の画面は本物版ではまだ読み込めない。
- マスタの登録 (`PUT /customers`・`PUT /products`) は backend 段 3 まで `501`。取引先の追加は、コード (必須・一覧の中で重ならない) を入れて送るが、今は断られる。
- 会社名: クレーム `tenantName` が無ければ空。
