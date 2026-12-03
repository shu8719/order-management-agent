# 本物版 (VITE_DATA_SOURCE=live)

本物版は、Firebase Auth でログインし、API (`openapi-fetch` と `contract/` の生成型) と Firestore の購読でデータを読む。架空データ版 (既定) と同じ `DataSource` を満たす (`src/app/shared/data/live-data-source.ts`)。単体テストと E2E は架空データ版で動かす。

## 環境変数

| 名前                              | 要否 | 例                      | 役割                                            |
| --------------------------------- | ---- | ----------------------- | ----------------------------------------------- |
| `VITE_DATA_SOURCE`                | 要   | `live`                  | 本物版を選ぶ (未指定・`fixture` は架空データ版) |
| `VITE_API_BASE_URL`               | 要   | `http://127.0.0.1:8000` | backend の API                                  |
| `VITE_FIREBASE_API_KEY`           | 要   | `demo-key`              | Firebase の Web API キー                        |
| `VITE_FIREBASE_PROJECT_ID`        | 要   | `demo-juhacchu`         | Firebase のプロジェクト                         |
| `VITE_FIREBASE_AUTH_DOMAIN`       | 任意 | `xxx.firebaseapp.com`   | Firebase Auth のドメイン                        |
| `VITE_FIREBASE_AUTH_EMULATOR_URL` | 任意 | `http://127.0.0.1:9099` | あれば Auth エミュレータにつなぐ                |
| `VITE_FIRESTORE_EMULATOR_HOST`    | 任意 | `127.0.0.1:8080`        | あれば Firestore エミュレータにつなぐ           |

足りない必須の変数があると、起動時に名前を挙げて止まる (`select-data-source.ts`)。Firebase の SDK は本物版のときだけ別の chunk (`LiveApp`) で読み込むので、架空データ版の bundle は増えない。

## 手元のエミュレータで確かめる

backend が無くても、ログイン・Firestore の購読 (AIオフィスが再読み込みなしに変わる)・停止された利用者の締め出しを確かめられる。

```sh
# 1. リポジトリの根で、Auth と Firestore のエミュレータを立てる (ルールは infra/firestore/firestore.rules)
./infra/firestore/node_modules/.bin/firebase emulators:start --project demo-juhacchu --only auth,firestore

# 2. apps/web で、種をまく (利用者・members・注文の要約・本日の数字・活動ログ)
pnpm emulators:seed            # ログイン: sato@example.com / password123 (approver)
                               #          suzuki@example.com (admin)、takahashi@example.com (viewer)

# 3. 本物版の dev server を立てる
pnpm dev:emulator              # http://localhost:4310

# 4. backend の代わりに、注文が届いて係が進む書き込みを起こす
pnpm emulators:seed receive    # 注文が 1 件届く (受付係が作業中、本日の受信が増える)
pnpm emulators:seed advance    # 進行中の注文を次の段階へ (紙が次の机へ移る)
pnpm emulators:seed stop sato  # 利用者を停止 (購読が断られ、ログイン画面へ戻る)
```

## 認証と API の扱い

- 役割と会社は ID トークンのカスタムクレーム `tenantId`・`role` (と、あれば `tenantName`) から読む。クレームが無ければログインさせない (`この利用者はまだ使えません…`)。
- API のリクエストには ID トークンを付ける。`401` か `403` なら `getIdToken(true)` で取り直して一度だけ再試行し、それでも断られたらログアウトしてログイン画面 (`/login?next=…`) へ戻す。ログイン後は `next` の画面へ戻る。
- Firestore の購読がルールで断られたら (停止された利用者など)、同じくログアウトする。
- 承認・差し戻しは表示していた版番号を送り、`409` は `ほかの担当者が先に更新しました` で扱う。

## contract にまだ無いもの (backend 段 2 以降)

本物版の画面は、次の値を持てない。架空データ版だけが持つ。

- 注文一覧 (`GET /orders`): タブごとの件数・並び順・1 ページの件数・版番号が応答に無い。タブごとに 1 ページ目を問い合わせて件数を数え、並び順は送らない。`status` はタブに入る status をカンマでつないで送る (backend の解釈は未定)。
- CSV 出力: まだ出していない件数が無い (`CSVを出力` と件数なしで出す)。
- 注文の確認: 受信日時 (購読中の要約から引く。無ければ `不明`)、確信度、候補の在庫数と推奨、入荷予定と仮引当、失敗の理由、回答納期の修正 (`LineEdit` に無いので送らない)、`409` の応答の型。
- 品番マスタ・在庫: 仮引当数と入荷予定。
- 設定: 利用者の一覧 (`GET /users` が無いので空で出す)。`GET /settings` が admin のみなので、approver・viewer が設定を開くと `403` になり、ログイン画面へ戻ってしまう (ui-spec は「見るだけ」)。
- 会社名: クレーム `tenantName` が無ければ空。
