# ステップ 6: 本物版への切り替え

仕様は `docs/prd.md` と `docs/spec/ui-spec.md` にある。設計書 (`docs/superpowers/specs/2026-12-01-juhacchu-ai-design.md`) 13.3 のとおり、画面ごとに分けて前倒ししてよい。

## Goals

- `src/app/shared/data/live-data-source.ts` を実装し、`DataSource` インターフェースを満たす。
  - API の呼び出しは、`src/app/shared/contract/api.d.ts` の生成型に基づく `openapi-fetch` のクライアントで行う。
  - Firestore の `orderSummaries` と `activity` の購読を、`useSyncExternalStore` で受ける (`tenants/{tenantId}/orderSummaries/{orderId}`。型は `firestore.d.ts`)。
  - 承認・差し戻し・修正のリクエストに版番号を付け、版番号の衝突を画面が `ほかの担当者が先に更新しました` で扱えるエラーとして返す。
- Firebase Auth のログイン・ログアウトがある。ログイン画面 (`メールアドレス` / `パスワード` / `ログイン`) からログインでき、API のリクエストにトークンを付ける。トークンは `getIdToken(true)` で取り直せる。
- API が `401` か `403` を返したら、トークンを取り直して一度だけ再試行し、それでも断られたらログイン画面 (`/login`) へ戻す。
- 利用者の役割 (`approver` / `admin` / `viewer`) と会社を、トークンから読んで画面の出し分けに渡す。
- `VITE_DATA_SOURCE=live` で本物版、それ以外で架空データ版が選ばれる。

## Non-Goals

- E2E を本物につなぐこと。E2E は `fixture` のままにする。
- 新しい画面や機能を足すこと。

## Technologies

- API のクライアント: `openapi-fetch` を生成型とともに使う。
- 購読: Firestore の購読を `useSyncExternalStore` で受け、画面の更新を再読み込みなしにする。
- 認証: Firebase Auth のメールアドレスとパスワードのログイン、トークンの取り直し。

## Definition of Done

- `pnpm build` が成功する。
- `pnpm test` がすべて通る (単体テストは `fixture` で動かし、`live-data-source.ts` は API と Firebase を差し替えて確かめる)。
- `pnpm check` が通る。
- `pnpm test:e2e` が `fixture` のままで通る。
- API の `401` と `403` でログイン画面へ戻ること、トークンの取り直しを `getIdToken(true)` で行うことを、単体テストで確かめている。
- `contract/` から生成した型 (`src/app/shared/contract/`) を手で編集していない。
- `VITE_DATA_SOURCE=live` で、手元の Firebase エミュレータと backend につなぎ、`pnpm exec vite --port 4310` の画面でログインして、アップロードした注文が AIオフィスで動く (係の状態と数字が再読み込みなしに変わる) ことを確かめてある。
- 本物版でも、Light と Dark のスクリーンショットを Chrome DevTools MCP で確かめてある。
- 画面の表記が `docs/spec/ui-spec.md` どおりである。
