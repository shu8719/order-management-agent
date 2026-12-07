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

## 5. 配色と書体 (SWEETIE 16 と角ばった見た目)

見た目の正本は `../../docs/superpowers/specs/2026-12-01-ui-visual-design.md` (5.1・5.2 の「改め」) と、`docs/superpowers/plans/pixel-office-mock/` のモック。アプリ全体の色は 16 色のパレット **SWEETIE 16** だけから取り、枠は太く角ばらせ、影は硬くする。値の正本は `src/styles/tokens/`。コントラストの E2E (`e2e/contract/tokens.spec.ts`) を通るように、16 色の中で割り当てを変えてよい (16 色の外の色は作らない)。

### 5.1 配色

16 色は `--p-color-sweetie-*` (名前は役割ではなく色名)。`--s-color-*` は、この 16 色 (か透明度違い) だけから `light-dark()` で組む。

| 色名                        | 値                                      | 色名                         | 値                                      |
| --------------------------- | --------------------------------------- | ---------------------------- | --------------------------------------- |
| night / plum / red / orange | `#1a1c2c` `#5d275d` `#b13e53` `#ef7d57` | yellow / lime / green / teal | `#ffcd75` `#a7f070` `#38b764` `#257179` |
| navy / blue / sky / cyan    | `#29366f` `#3b5dc9` `#41a6f6` `#73eff7` | white / silver / slate / ink | `#f4f4f4` `#94b0c2` `#566c86` `#333c57` |

| 役割                    | Light             | Dark                |
| ----------------------- | ----------------- | ------------------- |
| 背景 / 面               | white / white     | night / ink         |
| 文字 / 弱い文字         | night / slate     | white / silver      |
| カード・パネルの枠      | night             | silver              |
| 区切り                  | silver            | slate               |
| 影                      | night             | night               |
| 主ボタン・リンク・focus | blue (白い文字)   | cyan (night の文字) |
| ナビ                    | ink (選択は blue) | navy (選択は blue)  |

- Dark の主色は blue ではなく cyan。blue は ink の上で 4.5:1 に届かないため。
- 旧 SVG のキャラクターと `--s-color-office-*` は削除した。`--s-color-*` はすべて 16 色 (か透明度違い) で、検査の対象外はない。

### 5.2 状態の色と係の色

- **状態の色**: 作業中=blue (白い文字)、確認待ち=orange (面は yellow、Dark は navy の面に yellow の文字)、完了=green (night の文字)、待機=slate / silver、危険=red。必ず文字のラベルと一緒に出す。確認待ちは、橙の線と橙の外光も持つ。
- **黄色とオレンジは「確認待ち」だけ**: 使ってよい token は `state-waiting*`・`warning*`・`highlight*` と、ナビの確認待ちの件数バッジ。ほかの token には使わない (E2E が token の定義を検査する)。この決まりはすべての画面に及ぶ。在庫の不足 (仮引当より少ない) の注意は danger、取り込みの注記 (読めない行・未知の品番) は info を使う。画面の CSS が `warning*` を使っていないかは `src/styles/waiting-color-usage.test.ts` が検査する (品番マスタと在庫は `state-waiting*`・`highlight*` も不可)。
- **係の色** (`--s-color-agent-*`): 係の絵がドット絵の PNG になったので、今は**予約**で、見た目には使わない (契約の「ある」検査のために残す)。状態の色と色相が 20° 以上離れる 16 色は plum・red・teal・cyan・silver だけなので、2 組は色を分け合う: 照合係 = 課長 (plum)、読取係 = 在庫係 (Dark では cyan)。
- すべて `--s-*` の Semantic token にし、コンポーネントは `--p-*` や生の値を参照しない。

### 5.2.1 枠・影・角丸

- 角丸は `--s-radius-xs`〜`-lg` が 2〜4px。円 (点・丸い印) だけ `--s-radius-full`。
- カード・パネル・ボタン・入力欄・ダイアログの枠は `--s-border-width-thick` (2px)。
- 影は硬い影だけ。`--s-shadow-hard-sm` (`0 3px 0`) と `--s-shadow-hard-md` (`0 4px 0`)、色は `--s-color-shadow`。ぼかした影は使わない (旧名 `--s-shadow-soft` などは硬い影を指す)。

### 5.3 書体

| 書体                                                                    | 使う場所                                             | 同梱                                                                                         |
| ----------------------------------------------------------------------- | ---------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| M PLUS Rounded 1c (SIL OFL)                                             | 見出し・係名・吹き出し・係のせりふ・ボタン           | `@fontsource/m-plus-rounded-1c` で同梱し、外部 CDN から読まない。太さは 500 / 700 / 800 だけ |
| OS の日本語ゴシック (`Hiragino Sans` / `Yu Gothic UI` / `Noto Sans JP`) | 本文・表・入力欄・数字 (`tabular-nums` で桁を揃える) | 同梱しない                                                                                   |

- 吹き出しの本文と係のせりふは本文と同じ大きさ (`--p-text-base` 相当)、係名はそれより 1 段大きくする。プロジェクター向けの特別な大きさは設けない。
- 書体の指定は Semantic token (例: `--s-font-family-display` と `--s-font-family-body`) に持たせる。

### 5.4 アイコンと絵

- ナビとボタンのアイコンは Lucide (`lucide-react`、ISC ライセンス)。アイコンは飾りとして `aria-hidden` にし、ボタンやリンクの名前は文字で持たせる。
- 部屋・キャラクター・紙 (注文書) は、島型オフィスのドット絵の PNG (`src/assets/office/`。pixel-agents の家具・人の部品 (MIT) と Metro City by JIK-A-4 (CC0) をもとに `tools/pixel-office/build.py` が組み立てる。出典・色の置き換えは `tools/pixel-office/README.md`)。部屋は 768 × 640px で、1 ドット = 4px の等倍。奥 → 人 → 手前 → 紙 → 吹き出し → 「動きを止める」の順に重ね、人は奥と手前の間に挟まる (夜は奥と手前の両方を差し替える)。人の座った姿は 2 コマのタイピングで、`object-position` を `steps(2)` で切り替えて**その場で**替える (人を動かすと手前の層とずれる)。止める・動きを減らす設定では 1 コマ目で止まる。カードと確認画面 (せりふ・段階の進み具合の顔の窓 42 × 36px) には、1 ドット = 3px の正面向きの PNG (portrait) を使う (表情の出し分けは無い)。すべて `image-rendering: pixelated`、飾りなので `alt=""`。座標は `layout.json`、状態は文字とチップで伝える。吹き出しは 231 × 80px の固定で、「ほかN件」が付くときはひとことを 1 行にする。絵の色は SWEETIE 16 の中にあり、`--s-color-*` は 16 色だけ (E2E が検査する)。
