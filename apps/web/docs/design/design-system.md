# デザインシステム指針

画面案 (`docs/meeting/2026-10-05/design.png`) は特定の条件 (幅 1920px・標準文字サイズ・Light・ポインタ操作) でのスナップショットである。実装ではピクセル値の固定再現ではなく、画面幅・ズーム・文字サイズ設定・配色・動きの設定に適応する形でデザインの意図を表現する。トークンの値の正本は `src/styles/tokens/` とする。

## 1. Cascade Layers (`src/styles/layers.css`)

詳細度が低く影響範囲の広い層から順に `@layer base, global, layout, components, utilities, theme` を宣言している。グローバル CSS とコンポーネント CSS はすべていずれかの `@layer` 内に書く。

| レイヤ       | ファイル                                                            | 役割                                                                    |
| ------------ | ------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `base`       | `tokens/primitives.css`, `tokens/semantic.css`, `base/settings.css` | トークンと文書設定のカスタムプロパティ定義                              |
| `global`     | `global/reset.css`, `global/typography.css`                         | `:where()` による詳細度 0 のリセットと要素の既定スタイル                |
| `layout`     | `layout/primitives.css`                                             | Every Layout パターンの汎用コンポジション (`.l-stack`, `.l-sidebar` 等) |
| `components` | `components.css`, 各コンポーネントの `.css`                         | 共有 UI 部品とコンポーネント固有レイアウト                              |
| `utilities`  | `utilities.css`                                                     | `.visually-hidden` と `prefers-reduced-motion: reduce` の一括抑止       |
| `theme`      | `theme.css`                                                         | `html[data-theme]` による `color-scheme` 切替と OS `text-scale` 連携    |

## 2. 2-Tier Token (`--p-*` と `--s-*`)

アプリ固有の Component token (`--slot-*` 等) は作らず、Primitive と Semantic の 2 層で構成する。

- **Primitive (`--p-*`)**: `@property` 登録した明度・色相と `oklch(from ...)` で導出したパレット、Fluid Typography、余白・角丸・影のスケール。`src/styles/tokens/` の外からの直接参照は stylelint が止める。
- **Semantic (`--s-*`)**: レイアウトとコンポーネントから参照する意味付きトークン。色は `light-dark()` で Light / Dark 両対応とし、コントラスト比 (文字 4.5:1、境界・focus 3:1) は `e2e/contract/tokens.spec.ts` が検査する。

## 3. Typography と 3 種の余白区分

ユーザーの文字サイズ設定 (`1em`) を基準に `--p-text-base: clamp(1em, 16px + 0.05svi, 1.125em)` と `pow()` で等比スケールを組む (WCAG 1.4.4)。文字を 200% に拡大したときの振る舞いに応じて余白トークンを 3 系統に分けている。

| トークン系統         | 単位         | 用途                                                                                     |
| -------------------- | ------------ | ---------------------------------------------------------------------------------------- |
| `--s-space-gutter-*` | `lh`         | 段落・見出しなど文章内の余白 (要素自身の行高に連動)                                      |
| `--s-space-gap-*`    | `rlh`        | セクション間・カード間など垂直方向のリズム (ルート行高に連動)                            |
| `--s-space-layout-*` | `px` `clamp` | カード内余白・グリッド gap などの構造余白 (文字拡大で余白が膨張して横あふれするのを防ぐ) |

同様に、コントロールの境界線幅 (`--s-border-width-*`) は文字拡大時も視認性を保つため `rem`、装飾の区切り線 (`--s-divider-width-*`) と角丸 (`--s-radius-*`) は拡大時も形状が崩れないよう `px` で定義している。

## 4. Every Layout プリミティブ (`src/styles/layout/primitives.css`)

固定ピクセルのブレークポイントを増やす代わりに、コンテンツと利用可能領域から自律的に折り返すコンポジションクラスを用意している。

- `.l-stack`: 垂直方向のフロー (`--stack-space`)
- `.l-cluster`: 折り返し可能な水平グループ (`--cluster-space`、`--cluster-align`、`--cluster-justify`)
- `.l-sidebar`: 主カラムとサイドカラムの 2 列構成 (`--sidebar-space`、`--sidebar-side-width`。幅が足りなければ自動で 1 列に積まれる)
- `.l-switcher`: コンテナ幅の閾値 (`--switcher-threshold`) で横並びから縦積みへ切り替わる構成
- `.l-center`: 最大幅 (`--center-max`) と左右ガター (`--center-gutter`) を持つ中央寄せコンテナ
- `.l-box`: 背景・枠線・角丸・内余白を持つサーフェス容器 (`--box-padding`、`--box-bg`、`--box-border`、`--box-radius`)
- `.l-reel`: 2 次元テーブル等を局所的に横スクロールさせるコンテナ (ページ全体の横あふれ防止)
