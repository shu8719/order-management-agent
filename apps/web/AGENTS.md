# AGENTS.md

日本語UIの受発注AI（AIオフィス・確認待ち・注文一覧・注文の確認・品番マスタと在庫・設定・ログイン）。ルーターは React Router を使い、画面ごとにURLを持たせる。データは `src/app/shared/data/` の「データの入口」だけから読む。入口は架空データ版と本物版があり、環境変数 `VITE_DATA_SOURCE`（`fixture` / `live`）で切り替える。単体テストと E2E は `fixture` で動かす。`contract/` から生成した型（`src/app/shared/contract/`）を手で編集しない。(`CLAUDE.md` はこのファイルへの symlink)

パッケージマネージャは `pnpm` のみを使い (`npm` / `npx` は使わず一時実行は `pnpm dlx`)、ブラウザ確認で dev server を起動するときは人間の `pnpm start` (`4200`) を避けて `--port 4310` など別ポートを使う。

## TDD

実装はテスト駆動で進める。

1. 実装の前に、作るものの受け入れ条件から、テストリストを作る。受け入れ条件の 1 件ごとに、それを確かめるテストを 1 件以上対応させる。
2. テストリストから 1 件を選び、テストを書いて、失敗することを確かめる。
3. そのテストを通す実装を書き、テストが通ることを確かめる。
4. テストが通る状態を保ったまま、リファクタリングする。
5. テストリストが尽きるまで 2 から 4 を繰り返す。途中で気づいたケースは、テストリストに足す。

## React

React 19 + TypeScript + Vite で書く。コードを書く前に、次を読む。

- `docs/react/style-guide.md` (ファイル構造、状態管理、コンポーネントの役割)
- `docs/react/best-practices.md` (Effect、フォーム、ネイティブ要素との組み合わせ)
- 使う API が `react.dev` でどう説明されているか分からないときは、`react.dev/reference` の該当ページを読んでから書く。記憶にある古い書き方 (クラスコンポーネント、`forwardRef`、`defaultProps`、`React.FC`) は使わない。

単体テストは Vitest と Testing Library で書き、要素は `getByRole` / `getByLabelText` など利用者から見える手がかりで取る (`data-testid` や class 名で取らない)。操作は `@testing-library/user-event` で起こす。

## Web UI

- 画面の構成と表記は `docs/spec/ui-spec.md`、デザイントークンとレイヤの設計は `docs/design/design-system.md` を確認する。
- UI や CSS を書く前に、`modern-web-guidance` プラグイン (`pnpm dlx modern-web-guidance@1.0.2 search/retrieve`) で最新の Web 標準パターンとフォールバックを検索する。使えるかどうかは、ガイドの Fallback strategies にある Baseline の状態と対応バージョンで判断する。
- `mdn` MCP (`get-compat`) は、ガイドが扱っていない機能と、Baseline では分からない細かい対応を確かめるときに使う。細かい対応とは、機能の一部や property の値ごとの対応、部分対応、フラグや接頭辞の付いた対応を指す。
- 必要に応じて、`google-developer-knowledge` MCP (`retrieving-developer-knowledge` スキル) で `web.dev` / `developer.chrome.com` の解説を確認する。
- ボタン、フォーム部品、ポップオーバー、開閉要素はネイティブ HTML 要素と宣言的属性を優先し、`<div>` と JS で標準ウィジェットや位置計算を自作しない。すべてのフォーム部品に `<label>` (見せない項目名は `.visually-hidden`) を付け、キーボードだけで全操作が完結するようにする。
- スタイルは `@layer base, global, layout, components, utilities, theme` の中で管理する (コンポーネントの `.css` も `@layer components { }` 内に書く)。生の値や `--p-*` を直接参照せず、Semantic token (`var(--s-*)`) と論理プロパティを使う。Baseline newly available の外の機能はフォールバックを先に書き、`@supports` で包む。
- UI を変更したら `pnpm check` と `pnpm test:e2e` を通し、`chrome-devtools` MCP で Light / Dark の表示・アクセシビリティツリー・コンソールエラー 0 件・Core Web Vitals を確認する。ページは `new_page` で足さず、ブラウザが最初から開いているページを `navigate_page` で使う (最後のページは `close_page` で閉じられず、`about:blank` のタブが残るため)。確認を終えたら、そのページを `about:blank` へ移し、起動した dev server を止める (ステップの終わりの確認は、次の「ステップの終わり」に従う)。
- 開閉・出現・退出・遷移など動きのある UI は、`chrome-devtools` MCP の `evaluate_script` で操作を起こし、`requestAnimationFrame` ごとに対象の位置 (`getBoundingClientRect()`)・不透明度・表示状態・内容を配列に積んで返させ、開き始めから閉じ終わるまでの全フレームで値が途切れずに変わることを確かめる (`screencast_start` の `.mp4` はフレームを読めないので判定に使わない)。止まった状態の値やスクリーンショットだけで「動く」と判定しない。
- 画面の中で物が場所を移る・出る・消える動きには Motion for React (`motion`) を使う。読み込みは `LazyMotion` に絞り (features は、紙の移動の `layoutId` に要る `domMax` を動的 import で後から読む。`domAnimation` には layout アニメーションが無い)、要素は `m.*` にする。動きを減らす設定には、アプリの根元の `MotionConfig reducedMotion="user"` で対応する。ハーネスの CSS 検査は Motion が付けるスタイルに効かないので、**Motion は動き (位置・大きさ・透明度・回転) にだけ使い、色・余白・枠・影は CSS (Semantic token) で書く**。Motion の動きも、上の「動きのある UI」の手順で全フレームを確かめる。動きは次のように使い分ける (詳しくは `../../docs/superpowers/specs/2026-12-01-ui-visual-design.md` 5.4)。

  | 動き                                                                    | 作り方                                                                    |
  | ----------------------------------------------------------------------- | ------------------------------------------------------------------------- |
  | 画面の切り替え (ナビ、確認画面への移動)                                 | React の `<ViewTransition>` (React Router 8 の `viewTransition` は非推奨) |
  | 画面の中で物が場所を移る、出る・消える (紙が机から机へ移る、紙が消える) | Motion (`layoutId`、`AnimatePresence`、`animate`)                         |
  | 繰り返しの小さな動き (タイピング、「!」の弾み、呼吸)                    | CSS アニメーション (`utilities.css` の一括停止が効く)                     |
  | ポップオーバー・ダイアログの開閉                                        | CSS (`@starting-style`、`transition-behavior: allow-discrete`)            |

## ステップの終わり

`docs/step-N/plan.md` のステップは、Definition of Done (ステップ 4 は最終確認も) を満たしたら、次の順に締めくくる。複数のステップをまとめて頼まれても、ステップごとにここで止まる。

1. `pnpm exec vite --port 4310` の画面を Chrome DevTools MCP で開き、Light と Dark のそれぞれで、画面全体を `take_screenshot` (`fullPage: true`) で `docs/step-N/screenshot-light.png` と `docs/step-N/screenshot-dark.png` に保存する。
2. `pnpm step:technologies` で、このステップの変更から技術要素の候補を出す。文字列だけが一致した誤検出を除き、計画の Technologies と見比べる。
3. スクリーンショットも含めて commit する。
4. 次を報告して、応答を終える。ページと dev server は開いたままにし、ユーザーが画面を操作して確かめられるようにする。報告の直前に `pnpm step:focus` で、このセッションのターミナルをブラウザの前に出す。
   - 画面: 保存したスクリーンショットのパス
   - 使った機能: 技術要素ごとに 1 行で、使ったファイルと、画面や挙動での役割
   - 計画の Technologies に挙げたのに使わなかった要素と、除いた誤検出
5. 次のステップは、ユーザーが報告を確かめて進むよう指示してから始める。始める前に dev server を止める。開いたままのページは閉じず、次の確認で `navigate_page` で使い直す。
