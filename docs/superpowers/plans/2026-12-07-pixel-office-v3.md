# 受発注AI 画面 — AIオフィスの島を 2×3 にし、流れを番号で示す 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AIオフィスの部屋を、ユーザーが承認した見本（`docs/superpowers/plans/pixel-office-v3-preview/`）の 3×2 の島に差し替える。上の列 ①受付係・②読取係・③照合係（下向き）、下の列 ④在庫係・⑤回答係・⑥課長（右から左、上向き）。紙は時計回りに島を一周する。吹き出しの左上に ①〜⑥ の番号を出し、机の継ぎ目の矢印と合わせて流れを分かりやすくする。

**Architecture:** v2（`2026-12-04-pixel-office-v2.md`）と同じ。`tools/pixel-office/build.py` が層（奥・人・手前）と `layout.json` を書き出し、アプリの `room-layout.ts` が `layout.json` から座標を作る。見本を作った `tools/pixel-office/build_v3_preview.py` の配置を `build.py` に取り込み、アプリの出力を v3 にする（v2 の出力は置き換える）。

**Spec:** 承認された見本 `docs/superpowers/plans/pixel-office-v3-preview/`（768×640、`layout.json` の `step`・`bubble.badge`・`flow_arrows`）。v2 と前の計画の Global Constraints はそのまま有効。

**ブランチ:** `feat/office-v3`（確認待ち・活動ログのスクロールのコミット 37bff68 を含む）。

## Global Constraints

- v2 の計画の Global Constraints をすべて守る（AGENTS.md、16 色、黄色・オレンジは確認待ちだけ、等倍、重なりの順 奥 → 人 → 手前 → 紙 → 吹き出し → II のボタン、夜の部屋、パソコンは各人の正面、吹き出し 231×80、カードの縦並び、スマホの並び、読み上げ、MIT の表記）。
- 部屋は 768×640。部屋の幅が 768px（枠込み 772px）未満ではカードの縦並び（変わらない）。部屋の横に並ぶ確認待ち・活動ログの高さは、新しい部屋の高さに合わせる（37bff68 の仕組みを使う）。
- 席と順: ①受付係（上・左）②読取係（上・中）③照合係（上・右）④在庫係（下・右）⑤回答係（下・中）⑥課長（下・左）。上の列の吹き出しは上（しっぽは下）、下の列は下（しっぽは上）。
- 番号: 吹き出しの左上の `bubble.badge` の位置に ①〜⑥ を HTML で出す（読み上げでは係名の前に「1番目」などを読ませるか、番号は飾りにして係名だけを読ませるか、どちらかに決めて理由を書く）。カードの縦並びでも同じ番号を出す。
- 紙の流れ（`paper-plan` の段階の順）は今のまま。紙の移る先の座標だけが変わる。

## Review Focus

1. **見本との一致**: 奥＋人＋手前が v3 の見本と 1 画素も違わない（E2E の画素の比較を v3 の見本に向け直す）。
2. **下の列の吹き出し 3 つと「!」・紙・番号札**: 重ならず、部屋の中に収まる（単体の予算のテストと E2E を新しい座標で）。
3. **番号の読み上げ**: リストの順（①〜⑥）と番号が合い、読み上げが二重にならない。
4. **右のパネル**: 部屋が 640px になっても、確認待ち・活動ログが部屋の高さに収まる。

---

### Task 1: 素材を v3 の並びで書き出す

- `build.py` に v3 の配置（`build_v3_preview.py` の座標・矢印・`step`・`badge`）を取り込み、アプリの出力（`apps/web/src/assets/office/` の層・人・`layout.json`）を v3 にする。`build_v3_preview.py` は役目を終えたら消すか、`build.py --preview` に統合する。
- `build.py --check` は v3 の見本と比べる。v2 の見本のフォルダは記録として残してよいが、検査の対象から外す。
- Commit: `feat(web): island office art in a 3×2 layout with flow arrows`

### Task 2: アプリを v3 の並びにする

- `room-layout.ts`・`OfficeRoom.tsx`/`.css`・`CrewBubble.tsx`/`.css`・E2E の画素の比較（見本を v3 に）・予算のテスト・「!」の位置・紙の置き場所・番号の表示（部屋とカード）・`ui-spec.md` 3.1。
- 確認: `cd apps/web && pnpm check && pnpm test && pnpm test:e2e`、`build.py --check`、Light / Dark × 1440 / 1366 / 1280 / 760 / 390 のスクリーンショットを見て、見本と同じ並びで吹き出しが重ならないこと。
- Commit: `feat(web): AI office in a 3×2 island with numbered steps`

### Task 3: 確かめて、スクリーンショットを撮り直す

- 本番相当のビルドで Light / Dark・コンソールエラー 0・紙の移動（時計回りに一周）・II のボタン。手元の本物版で紙が島を一周すること。`apps/web/docs/step-7/` を撮り直す。
- Commit: `docs(web): 3×2 island office screenshots`
