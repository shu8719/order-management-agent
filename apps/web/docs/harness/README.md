# Web UI ハーネスの構成

このリポジトリの Web UI ハーネスは、特定の画面専用の自作スキルや長大な手順書を作らず、他のプロジェクトへそのまま持ち出せる **CSS 基盤・静的 lint・汎用 E2E 品質ゲート・公式 Plugin / MCP** の 4 層で構成している。

## 4 層構成

| 層                               | 役割                                                     | 実体                                                                                                  |
| -------------------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| **1. コード基盤**                | エージェントが参照するトークン・レイヤ・レイアウトの手本 | `src/styles/` (`@layer`、`--p-*` / `--s-*` の 2-tier token、`lh` / `rlh` / `px` clamp、Every Layout)  |
| **2. 静的検査**                  | Baseline 外の機能・生値・物理プロパティを機械的に止める  | `.browserslistrc`、`stylelint.config.mjs` (`use-baseline`、`declaration-strict-value`、`logical-css`) |
| **3. 実行時ゲート & 公式ツール** | アプリ非依存の品質基準で検証し、公式情報源から探索させる | `e2e/` (WCAG 2.2 AA `axe`、トークンコントラスト、Core Web Vitals、200% Reflow)、公式 Plugins / MCP    |
| **4. 仕様と最小の指針**          | 「何を作るか (What)」とツール・完了条件の案内            | `docs/prd.md`、`docs/spec/ui-spec.md`、`docs/design/design-system.md`、`docs/react/`、`AGENTS.md`     |

## 公式 Plugins・Skills・MCP

| 種別          | 名前                                                            | 用途                                                                                                                                    |
| ------------- | --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Claude Plugin | `modern-web-guidance@googlechrome`                              | モダン Web の実装パターンとフォールバック、Baseline の状態の検索                                                                        |
| Claude Plugin | `chrome-devtools-mcp@chrome-devtools-plugins`                   | 実ブラウザ操作・a11y 監査・LCP/CWV トレース分析                                                                                         |
| MCP + Skill   | `google-developer-knowledge` + `retrieving-developer-knowledge` | `web.dev` / `developer.chrome.com` 公式ドキュメント検索 (`DEVELOPERKNOWLEDGE_API_KEY` を使用)                                           |
| MCP           | `mdn`                                                           | ガイドに無い機能と、Baseline では分からない細かい対応 (機能の一部や値ごと、部分対応、フラグ、接頭辞) の互換表 (`get-compat`) の確認     |
| MCP           | `axe` (Deque Axe MCP Server)                                    | 画面のアクセシビリティ検査。初回だけ `axe.deque.com` で無料プランに申し込んで Activate し、`npx @deque/axe-auth@1.9.1 login` で認証する |

## セットアップと検証コマンド

```sh
pnpm install

# ローカル環境変数 (Google Developer Knowledge MCP の API キー。任意)
cp .mise.local.toml.template .mise.local.toml
mise trust .mise.local.toml

# 公式 Plugin / Skill の導入
claude plugin marketplace add ChromeDevTools/chrome-devtools-mcp --scope project
claude plugin marketplace add GoogleChrome/modern-web-guidance --scope project
claude plugin install chrome-devtools-mcp@chrome-devtools-plugins --scope project -y
claude plugin install modern-web-guidance@googlechrome --scope project -y
pnpm dlx skills experimental_install

pnpm check      # Prettier + tsc + ESLint (React Hooks / jsx-a11y) + Stylelint
pnpm test       # Vitest + Testing Library
pnpm test:e2e   # WCAG 2.2 AA / Token Contrast / Cascade Layer / Core Web Vitals & Reflow
pnpm build      # Production build

# ユーザー設定を混ぜずリポジトリ設定のみで起動する。
# デモの実況の hook (.claude/settings.demo.json) も、この起動のときだけ読み込む
pnpm demo:claude
```
