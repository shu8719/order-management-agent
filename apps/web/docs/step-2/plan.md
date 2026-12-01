# ステップ 2: AIオフィス

仕様は `docs/prd.md` と `docs/spec/ui-spec.md` (3.1 AI オフィス) にある。データは架空データ版の入口 (`VITE_DATA_SOURCE=fixture`) から読む。

## Goals

- 画面を開くと、上段に 4 つの数字 (`本日の受信` (`アップロード {N}`・`メール {N}` の内訳を併記。FAX は無い) / `無修正承認率` / `確認待ち` (最長の待ち時間を併記) / `平均処理時間`) が並ぶ。「自動確定率」の表記は置かない。`本日の受信`・`無修正承認率`・`平均処理時間` は `StatsDoc` (`DataSource.subscribeStats`、`docs/prd.md` 「StatsDoc」) から出し、`null` のときは `—` を出す。`確認待ち` の件数と最長の待ち時間は、`orderSummaries` から画面が計算する。
- 中央に、正面フラットのオフィスがある。
  - 机が 3 列 × 2 行 (受付係・読取係・照合係 / 在庫係・回答係・課長) に並び、幅が狭いときは列を減らす。
  - 各机は、SVG のキャラクター (係ごとに服の色を変える)、机とモニター、頭上の吹き出し (状態のラベルと主な作業 1 行)、係名と仕事の説明で作る。
  - 状態は `作業中` (青) / `確認待ち` (橙) / `完了` (緑) / `待機` (灰) を、色と文字で示す。
  - 1 つの係が複数の注文を持つときは、吹き出しに主な作業 1 件と `ほか{N}件` を出す。
  - 課長の机は `needs_review` と `awaiting_approval` の件数を出す。名前は `approver`・`admin` には `課長（あなた）`、`viewer` には `課長`。
  - 机を押すと、その係が持つ注文の一覧が開く。確認待ちの係の机は、その注文の確認画面 (`/orders/:id/review`) へ移る。課長の机は確認待ち (`/reviews`) へ移る。
  - 作業中はタイピングの小さな動き、確認待ちは「!」の弾み。`prefers-reduced-motion: reduce` では止まる。
- 右に、`確認待ち` の見出しのパネル (注文番号・取引先・理由・待ち時間と `確認を始める`) と、`活動ログ` (新しい順。`ActivityDoc`、`DataSource.subscribeActivity`) がある。
- 架空データ版の入口が `OrderSummary` の配列と活動ログを返し、更新を模擬する。更新で、再読み込みなしに机の状態・数字・パネル・ログが変わる。
- 係の状態を、`OrderSummary` の配列から計算する純粋関数 `deriveAgentStates(summaries, now): AgentState[]` を `src/app/shared/domain/agent-state.ts` に置く。規則は `docs/prd.md` 「5. 係の状態の計算規則」。

## Non-Goals

- 確認待ちの一覧、注文一覧、注文の確認の中身。ステップ 3 以降で達成する。
- 本物の Firestore の購読。ステップ 6 で達成する。
- `注文書をアップロード` の中身 (ダイアログの見た目の枠までは、このステップで作ってよい)。

## Technologies

- オフィスの配置: 机の並びを減らす切替に Container Queries を使う。
- 係の注文一覧: `<dialog>` または Popover API で開く。
- 机の動き: CSS アニメーションで作り、`prefers-reduced-motion` で止める。
- 状態の色: `light-dark()` と `color-mix()` を使うトークンで、Light と Dark の両方で読める色にする。

## Definition of Done

- `pnpm build` が成功する。
- `pnpm test` がすべて通る。
- `pnpm check` が通る。
- `docs/css-ui/features.md` の「使う場所」に当たる機能を、その一覧の方針どおりに使っている。
- `deriveAgentStates` の単体テストが、規則の 4 状態 (`作業中` / `確認待ち` / `完了` / `待機`)、`ほかN件`、直近 10 分の境界 (ちょうど 10 分と、それを超えた場合) を網羅している。同じ入力から必ず同じ状態になる。
- 動きのある UI (机の動き、ダイアログの開閉) を、`AGENTS.md` の「動きのある UI」の手順で、`requestAnimationFrame` ごとの値を積んで全フレームで確かめてある。`prefers-reduced-motion: reduce` で止まることも確かめてある。
- 4 つの数字の元 (`StatsDoc` の値、`null` のとき、`確認待ち` の件数と最長の待ち時間の計算) を単体テストで確かめている。
- 机がネイティブのボタンで、キーボードだけで操作できる。読み上げで「照合係、確認待ち、…」のように状態と内容が読める。
- 画面の表記が `docs/spec/ui-spec.md` どおりである (`確認待ち` が複数ある箇所は、テストが役割と範囲で絞って探している)。
- `docs/prd.md` 「AI オフィス」の受け入れ条件を、`pnpm exec vite --port 4310` の画面を Chrome DevTools MCP で操作して一つずつ確かめ、すべて満たしている。
- Light と Dark のスクリーンショットを Chrome DevTools MCP で確かめてある。
