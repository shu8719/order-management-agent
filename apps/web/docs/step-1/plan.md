# ステップ 1: 画面の骨格とデータの入口

仕様は `docs/prd.md` と `docs/spec/ui-spec.md` にある。見た目は `../../docs/superpowers/specs/2026-12-01-ui-visual-design.md` (5.1・5.2・5.4) と `docs/design/design-system.md` 5 章にある。このステップは、見た目の設計書 6 章の「軽い版」の範囲で作る。

## Goals

- 左のナビゲーション (`AIオフィス` / `確認待ち` / `注文一覧` / `品番マスタ・在庫` / `設定`、下部に利用者名と役割) と、上部の帯 (画面名・会社名・最終更新時刻・検索欄・`注文書をアップロード`) が、ログイン以外の全画面に共通で並んでいる。
- ルーターが次の URL を開く。存在しない URL は `AIオフィス` (`/`) へ戻る。
  - `/` AIオフィス、`/reviews` 確認待ち、`/orders` 注文一覧、`/orders/:id/review` 注文の確認、`/master` 品番マスタ・在庫、`/settings` 設定、`/login` ログイン
  - 各画面は画面名の見出しだけを持つ枠でよい。
- ナビ下部の利用者名と役割、上部の会社名は `getCurrentUser()` から出す。上部の最終更新時刻は、購読した `orderSummaries` の `updatedAt` の最新値にする (注文がなければ出さない)。
- 利用者がテーマ (Light / Dark) を切り替えられ、どちらでも画面が読める。
- ログイン画面が `docs/spec/ui-spec.md` の表記 (`メールアドレス` / `パスワード` / `ログイン`、「新規登録」は置かない) で見た目だけ出来ている。送信しても何も起きなくてよい。
- 「データの入口」の型と空の実装がある。
  - `src/app/shared/data/data-source.ts` に `DataSource` インターフェースを置く (`orderSummaries` と活動ログの購読、注文の操作など、後のステップで必要になるものを型だけで定める。型は `src/app/shared/contract/api.d.ts` と `firestore.d.ts` の生成型から作る)。
  - `DataSource` は次を持つ: `getCurrentUser(): CurrentUser` (`{ uid, displayName, role: 'admin' | 'approver' | 'viewer', tenantName }`。`docs/prd.md` 「CurrentUser」)、`subscribeOrderSummaries`、`subscribeStats`、`subscribeActivity`、`uploadDocument(file: File): Promise<DocumentUploadResponse>`。
  - `src/app/shared/data/fixture-data-source.ts` は架空データ版。このステップでは空の配列を返す実装でよい。ファクトリ関数が `{ role }` (既定は `approver`) を受け取って作る。テストは、このファクトリか Provider で役割を選ぶ。手元の確認では環境変数 `VITE_FIXTURE_ROLE` (`admin` / `approver` / `viewer`) で選ぶ。
  - `src/app/shared/data/live-data-source.ts` は本物版。未実装で、呼ぶと throw する。
  - 環境変数 `VITE_DATA_SOURCE` (`fixture` / `live`) で入口を選ぶ。未指定は `fixture`。
- デザイントークンの色を、見た目の設計書の A1 (コーポレート・ネイビー。`docs/design/design-system.md` 5.1・5.2) に合わせる。背景は白〜薄いグレー、文字と輪郭線は紺に近い墨色、左のナビは紺、主ボタンは青。状態の色 (作業中=青、確認待ち=橙、完了=緑、待機=灰) と係の色 (6 色。状態の色と取り違えない色相) も Semantic token として置く。Dark は、トークンの切り替えで文字と枠が読めれば足りる。
- 書体を `docs/design/design-system.md` 5.3 のとおりにする。M PLUS Rounded 1c を `@fontsource/m-plus-rounded-1c` で同梱し (500 / 700 / 800)、見出し・ナビ・ボタンに使う。本文と表は OS の日本語ゴシック。外部 CDN からフォントを読まない。
- ナビと上部のボタンのアイコンを Lucide (`lucide-react`) にする。
- Motion (`motion`) を依存に足し、アプリの根元に `MotionConfig reducedMotion="user"` と `LazyMotion` (`domAnimation`) を置く。このステップでは Motion で動かすものは無くてよい (ステップ 2 の紙の移動から使う)。

## Non-Goals

- 各画面の中身 (数字、机、一覧、表、フォームなど)。ステップ 2 以降で達成する。
- 本物版の入口の実装。ステップ 6 で達成する。
- 役割 (`approver` / `admin` / `viewer`) による操作の出し分け。各画面のステップで達成する。

## Technologies

- 画面の構成: 左ナビと本文の配置に Container Queries を使う。
- 画面の遷移: React Router で画面ごとに URL を持たせ、遷移を同じ文書の中で滑らかに切り替える View Transitions を使う (`prefers-reduced-motion: reduce` では止める)。
- テーマの切替: 切替部品を制御コンポーネントのフォームにし、アプリ全体の状態を Context と `useReducer` に持たせる。色は `light-dark()` を使うトークンで切り替える。
- データの入口: `DataSource` インターフェースと環境変数で、架空データ版と本物版を差し替える。
- 書体の同梱: `@fontsource/m-plus-rounded-1c` (unicode-range で分割され、使う字の分だけ読まれる)。
- アイコン: `lucide-react`。
- 動きの土台: Motion の `MotionConfig reducedMotion="user"` と `LazyMotion` (`domAnimation`)。要素は `m.*` を使う (`AGENTS.md` の Motion の決まり)。

## Definition of Done

- `pnpm build` が成功する。
- `pnpm test` がすべて通る。
- `pnpm check` が通る。
- `docs/css-ui/features.md` の「使う場所」に当たる機能を、その一覧の方針どおりに使っている。
- 存在しない URL を開くと、`AIオフィス` (`/`) へ戻る。
- ナビで今いる画面のリンクに `aria-current="page"` が付く (`/orders/:id/review` では `注文一覧` に付く)。
- 役割を `{ role }` で選んだ入口から、ナビ下部の利用者名・役割と上部の会社名が出ることと、`VITE_FIXTURE_ROLE` の選択を、単体テストで確かめている。
- `DataSource` インターフェースが `src/app/shared/data/data-source.ts` にあり、`live-data-source.ts` は呼ぶと throw する。`VITE_DATA_SOURCE` で入口を選ぶ単体テストがある。
- E2E の a11y 検査 (`e2e/a11y/home.spec.ts`) を、ルートの一覧で回す形に直し、全ルート (`/login` を含む) で違反が 0 件である。
- ナビ・上部・ログイン画面の表記が `docs/spec/ui-spec.md` どおりである。
- `pnpm exec vite --port 4310` の画面を Chrome DevTools MCP で開き、Light と Dark のスクリーンショットを確かめてある (枠が `ui-spec.md` の配置どおりに並び、文字と枠が読める)。
- ページズーム 200% でもページ全体が横スクロールしない。
- トークンが A1 の配色になっていて、コントラストの E2E (`e2e/contract/tokens.spec.ts`) が Light と Dark の両方で通る。状態の色と係の色が Semantic token にある。
- M PLUS Rounded 1c がアプリに同梱され、画面を開いたときにフォントを外部のドメインから読んでいないことを、Chrome DevTools MCP のネットワークの一覧で確かめてある。
- アプリの根元に `MotionConfig reducedMotion="user"` と `LazyMotion` があり、`motion` の読み込みが `LazyMotion` と `domAnimation` に絞られている (`motion` の全部入りの `motion.*` を使っていない)。
- 依存 (`motion`、`@fontsource/m-plus-rounded-1c`、`lucide-react`) を `pnpm` で足してある。

## 仕上げ (余裕があれば)

軽い版がそろってから相談して決める。今は作らない。

- ログイン画面: 左にオフィスの小さな絵 (6 人が机に並ぶ)、右にフォーム (見た目の設計書 5.7)。
