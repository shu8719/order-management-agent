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
uv run python scripts/dev.py seed     # 会社「大阪精機（開発用）」・data/samples の取引先 5 社・品番 20 件・在庫 14 件・入荷予定 5 件・利用者 3 人
JUHACCHU_LLM=canned uv run python scripts/dev.py

# 3. apps/web で、本物版の dev server を立てる (http://localhost:4310)
pnpm dev:local
```

- ポートを変えるときは `WEB_PORT=4311 pnpm dev:local`。同じプロジェクトの Vite がほかのポートですでに動いているときは、Vite が重複を検出して止まるので、`WEB_PORT=4311 pnpm dev:local --bypass-lock` にする。
- ログイン: `sato@example.com` (受注担当)・`suzuki@example.com` (管理者)・`takahashi@example.com` (閲覧者)。パスワードはどれも `password123`。
- 確かめた流れ (2026-12-03、写しは `docs/live/`): 受注担当でログイン (`01`) → 注文書をアップロード (`02`) → AIオフィスで紙が受付係から課長の机へ移る (`03-paper-*`) → 確認待ち (`04`) → 注文の確認 (`05`) → 承認して確定 (`06`) → 注文一覧で `CSVを出力（確定 1件）` (`07`) → 出力してダウンロード (`08`)。閲覧者で設定を開くと値・取引先・利用者が見え、ログイン画面へ戻されない (`09`)。値のあった項目を空にすると承認を止める (`10`)。
- 確かめた流れ (2026-12-04、段 3。写しは `docs/live/` の `13`〜`23`): 管理者 (`suzuki`) で品番マスタ・在庫を開く (`13`) → `在庫数を直す` で `P-2001` を 120 から 30 に (`14` は同じダイアログの写し) → 一覧が `30`・`12/4 時点`・入荷予定 `12/14・200` になる (`15`) → 受注担当 (`sato`) で見本の注文書 `data/samples/order-sample-01.pdf` をアップロード → 照合 (品番の完全一致) と在庫を経て、在庫係が `2行目のベアリング 6204ZZは在庫が足りません（必要 50、引当できる数 30）` で止まる。確認画面に候補の在庫数 (`在庫 1,200` など)、明細の在庫数、足りない明細の入荷予定とほかの注文の仮引当 (`入荷予定 12/14・200`・`仮引当 0`)、回答納期の欄が出る (`16`) → 回答納期を入れて `承認して再開` → 回答係が下書きを作り `最終承認待ち` (`17`。`件名: ご注文の受注確認とご回答` と本文) → `承認` で確定 (`18`) → 注文一覧で CSV を出力してダウンロード (`19`) → 品番マスタ・在庫に `P-1001` の仮引当 `200` が出る (`20`)。Dark の確認画面と品番マスタ (`21`・`22`)。品番の重なる CSV を登録すると `422` を `3行目: 品番がほかの行と重なっています` で出し、何も登録しない (`23`)。
- 決まった応答 (`JUHACCHU_LLM=canned`) の読取係は、見本の注文書と同じ 3 行 (`P-1001` 200本・`P-2001` 50個・`P-3001` 20個、注文番号 `KK-2026-1203-` + 注文書の中身から決めた8桁、希望納期 2026-12-18) を返す。中身は同じで、注文番号だけ注文書ごとに変わる (1 ページ目の画像が同じなら同じ番号になる。まったく同じファイルは次の行のとおりアップロードで断られ、ファイルは違っても 1 ページ目の画像が同じ注文書を送ると、読取の係が「同じ注文番号の注文がすでにあります」で止める。本物の Gemini では、別の注文書でも同じ注文番号が書いてあれば同じ守りが働く)。照合は完全一致なので、候補のカードは決まった品番 1 件だけで、`おすすめ` の札は出ない (`おすすめ` は品番が決まらない明細の 1 つ目の候補だけ)。回答の下書きの本文も決まった文。在庫を直さなければ、3 行とも在庫係を通って `最終承認待ち` になる。
- まったく同じファイルをもう一度送ると、重複の守りまで進まず、アップロードで `この注文書はすでに受信しています` と断られる。通しをやり直すときは、DB を作り直す (`docker compose down` してから `setup`・`seed`) か、ほかの PDF を送る。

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

## contract に入ったもの (backend 段 2・段 3)

- 注文一覧 (`GET /orders`): 1 回の問い合わせで、`items` (各行の `version`)・`total`・`page`・`page_size`・タブごとの件数 `counts` を読む。`status` はタブに入る status をカンマでつなぐ (「すべて」は送らない)。並び順は送らない (backend は受信の新しい順)。
- 注文の確認 (`GET /orders/{id}`): 受信日時 `received_at`・受信方法 `source`・確信度 `header_confidence` (注文番号・希望納期)・失敗の理由 `failure_reason`。
- 承認の修正: `LineEdit.reply_date` (回答納期)。
- CSV 出力 (`GET /exports`): まだ出していない件数 `pending_count` と過去の出力。`POST /exports` は出すものが無ければ `409 nothing_to_export` で、`NothingToExportError` (`出力する確定の注文はありません`) にして件数を読み直す。ほかの担当者の出力は注文の要約を変えないので、注文一覧は画面に戻ってきたとき (focus) にも件数を読み直す。
- 設定: `GET /settings`・`GET /customers`・`GET /products`・`GET /users` は閲覧者から読める。取引先は `code` を持つ。
- 利用者の停止・招待の失敗は `ErrorOut {code, message}`。停止の `last_admin` は `LastAdminError` (`最後の管理者は停止できません`)、招待の `conflict` と `upstream_failure` は `InviteError` (`このメールアドレスはすでに登録されています` / `招待を送れませんでした。しばらくしてからもう一度お試しください`)。

### 段 3 で入ったもの

- 品番マスタ・在庫 (`GET /inventory`、viewer から): 在庫の行がある品番だけを返し、`provisional` (有効な仮引当の合計)・`incoming` (今日以降の入荷予定、日付の順) を持つ。`as_of` は日時で、画面は東京の日付 (`12/4 時点`) だけを出す。在庫の行が無い品番は、在庫数・仮引当数・入荷予定を `なし` にする。
- 登録 (admin): `PUT /products`・`PUT /customers` は ID の無い `ProductIn[]`・`CustomerIn[]` を送り、code で入れるか更新する (送らなかった行は消さない)。画面は CSV の行だけ・足す取引先 1 件だけを送る。`PUT /inventory` は `InventoryEdit[] {product_id, on_hand}` (時点はサーバーの今)。品番マスタ・在庫の `在庫数を直す` から送る。
- 登録の `422` は `RowErrorsOut {detail: [{loc: ["body", 行の位置 (0 始まり), 項目名], msg, type}]}`。入口は `InvalidRowsError {rows: [{index, field, type}]}` にし、画面は `loc`・`type`・送った値から日本語の文を作る (`msg` は出さない。文の表は `docs/spec/ui-spec.md` 3.8)。
- 取引先コードの重なりは、backend と同じく前後の空白を除いて比べ、大文字小文字を区別する (`C001` と `c001` は別)。
- 注文の確認 (`GET /orders/{id}`): 候補の `MatchCandidate.on_hand`・`recommended` (画面は各明細の候補からそのまま読む。同じ品番がほかの明細の候補にあっても混ざらない)、明細の `OrderLineOut.stock {on_hand, as_of, provisional_others, incoming}` (入口の `incoming`。画面は明細の在庫数と、足りない明細の入荷予定・ほかの注文の仮引当)、`allocated_quantity`、在庫係の結果 `allocation_outcome` (`allocated`・`short`・`no_inventory_info`・`make_to_order`・`too_late`・`no_lead_time`・`no_product`。仮引当を戻した明細と在庫係がまだの明細は `null`)、回答係の下書き `reply_draft` (1 行目が `件名: …`)。`在庫が足りません` と入荷予定は `short` だけ、回答納期の欄は `short`・`no_inventory_info`・`too_late`・`no_lead_time` で、どちらも確認できる注文 (`needs_review`・`awaiting_approval`) だけに出す。
- 読み込み・ダウンロードの失敗: 品番マスタ・在庫の一覧を読み込めなければ `品番マスタ・在庫を読み込めませんでした。…`、CSV のダウンロードに失敗したら `CSVをダウンロードできませんでした。…` (`403` は `この操作の権限がありません`) を出す (処理しない Promise の拒否にしない)。
- 在庫の取り込み (`/inventory/imports`。CSV・Excel の `.xlsx`。写真の取り込みはまだ無く、入口も出さない) は本物版でも使える。ファイルを選ぶと差分の下書きが作られ (`POST /inventory/imports`)、`反映` (`POST /inventory/imports/{id}/apply`) を押すまで在庫も仮引当も変わらない。選んだ CSV 出力の分の仮引当は、反映のときに片付く。`やめる` は下書きを取り消す (`POST /inventory/imports/{id}/discard`)。断られた理由 (400・409・422) の文は ui-spec 3.8。列の見出しが違う在庫表は、設定の「在庫の取り込みの列の対応」で決める。

## まだ無いもの

本物版の画面は、次の値を持てない。架空データ版だけが持つ。

- 注文の確認: 取引先と受信日時の確信度 (`header_confidence` は注文番号と希望納期だけ)。
- 確定した注文 (CSV を出力した注文も) の仮引当は、在庫の取り込みで「反映済みの CSV 出力」に選んだ出力の分だけ片付く。選ばなかった分は残り、在庫を押さえ続ける。デモや smoke を同じ会社で繰り返すと引当できる数が減り続け、在庫係が `在庫が足りません` で止まるようになる。デモ用の会社でだけ、`juhacchu_operator` (BYPASSRLS。手元は `scripts/dev.py` の `operator-pw`、`127.0.0.1:5432/juhacchu`) で次の SQL を実行して戻す (確定していない注文の仮引当は残す)。配置した環境では `infra/deploy/README.md` の「確定した注文の仮引当」の手順でつなぐ。

  ```sql
  -- juhacchu_operator（BYPASSRLS）で実行する。:'tenant' はデモ用の会社の ID（psql -v tenant=<uuid>）
  UPDATE allocations SET cleared_at = now()
   WHERE tenant_id = :'tenant' AND cleared_at IS NULL
     AND order_id IN (SELECT id FROM orders WHERE tenant_id = :'tenant' AND status = 'confirmed');
  ```

- 在庫数の手直しは、最後に保存した人の値になる (版番号を持たない)。
- 会社名: クレーム `tenantName` が無ければ空。
