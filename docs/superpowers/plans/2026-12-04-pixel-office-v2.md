# 受発注AI 画面 — AIオフィスを pixel-agents の島型オフィスに差し替える 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AIオフィスの部屋の絵を、2dPig「Pixel Office」の正面図から、pixel-agents（MIT）の家具と人で組んだ上から見下ろす島型オフィス（4倍、768×624）に差し替える。係5人は 2×2 の島と島の端の席（回答係）に、課長は窓を背にした課長席に座り、空席を無くす。パソコンは各人の正面に置く。吹き出し・紙・「動きを止める」・カードの縦並び・読み上げなどの仕組みは、今のブランチ（`feat/pixel-office`）で作ったものをそのまま使う。

**Architecture:** 素材は `tools/pixel-office/`（pixel-agents から取った元の PNG と、ライセンスと、組み立てのスクリプト）から作り、出来上がりの PNG（部屋の奥・人・部屋の手前の重ね・紙）と座標（`layout.json`）を `apps/web/src/assets/office/` に置く。人は部屋の絵に焼き込まず、別の画像にして重ねる（タイピングの動き、カードの顔、確認画面の顔に使うため）。重なりの順は 部屋の奥 → 人 → 部屋の手前（島の机・パソコンなど、人の前に来るもの）→ 紙 → 吹き出し。

**Tech Stack:** 今のブランチと同じ。素材の組み立ては Python（`uv run --with pillow python -I`）。アプリは新しい依存を足さない。

**Spec:** ユーザーが承認した見本 `docs/superpowers/plans/pixel-office-v2-preview/`（`room-day.png`・`room-night.png`・`room-day-annotated.png`・`layout.json`・`README.md`）。前の計画 `docs/superpowers/plans/2026-12-04-pixel-office.md` の Global Constraints はそのまま有効。画面の正本 `apps/web/docs/spec/ui-spec.md` 3.1、見た目の指針 `apps/web/docs/design/design-system.md` 5 章。

**ブランチ:** `feat/pixel-office`（続き）。

## Global Constraints

- 前の計画（`2026-12-04-pixel-office.md`）の Global Constraints をすべて守る（AGENTS.md、16 色、黄色・オレンジは確認待ちだけ、Light / Dark と夜の部屋、状態はアイコン＋文字、紙は実際の受け渡しだけ、「動きを止める」と動きを減らす設定、狭い幅はカードの縦並び、スマホは確認待ちが一番上、係の状態はリスト、確認待ちが増えたときだけ読み上げ、本物の Firebase・API を呼ばない、自分で起動したものだけ止める）。
- 部屋は 768×624（192×156 の 4 倍）、等倍で表示し拡大・縮小しない。部屋の幅が 768px（枠込み 772px）未満ではカードの縦並び。
- 席: 受付係（島の上・左、下向き）、読取係（島の上・右、下向き）、照合係（島の下・右、上向き）、在庫係（島の下・左、上向き）、回答係（島の左端、右向き）、課長（奥の課長席、下向き）。紙の流れ 受付→読取→照合→在庫→回答→課長。空席は無い。
- 各人のパソコンはその人の正面（見本の `layout.json` の `pc.center_x` が人の中心と同じ）。紙の置き場はパソコンの横で、人の下にしない。
- 吹き出しは 231×80。照合係と在庫係は人の下に出し、しっぽを上に向ける（ほかの 4 人は上に出し、しっぽは下）。吹き出しは人の顔・パソコンの画面・紙の置き場・ほかの吹き出し・「動きを止める」の場所に重ならない。
- 絵は SWEETIE 16 の色だけ（素材の色は置き換える）。床・机・壁に黄色・オレンジを使わない（見本どおり、机は灰色のスチール）。
- ライセンス: pixel-agents は MIT（`Copyright (c) 2026 Pablo De Lucca` と許諾文を残す）。人の絵のもとは JIK-A-4「Metro City」（CC0）。画面の素材の表記と README を、使っている素材に合わせて書き直す。2dPig「Pixel Office」の素材をもう使わないなら、その PNG・表記を外す。
- コミットの最後に `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## Review Focus

1. **島の上の段の人が机とパソコンの後ろに隠れる・下の段の人が椅子の前に出る**: 重なりの順（奥 → 人 → 手前 → 紙 → 吹き出し）が見本と同じに見える。→ Task 1 のテスト `layers composite to the preview`（奥＋人＋手前を重ねた絵が見本の `room-day.png` と画素単位で一致する）。
2. **照合係・在庫係の吹き出しが下に出る**: しっぽが上を向き、吹き出しの中身・ボタン・読み上げは上に出る吹き出しと同じ。→ Task 2 のテスト `bubbles below the crew point up`。
3. **紙の番号札が人・パソコンの画面・ほかの札に重ならない**: 机ごとの右（または左）の余白を、新しい座標から計算し直す。→ Task 2 の単体テストと E2E（前のブランチの検査をそのまま新しい座標で）。
4. **カードの縦並びと確認画面の顔**: 上を向いて座る照合係・在庫係も、カードと確認画面では顔が見える（正面向きの絵を使う）。→ Task 2 のテスト `portraits face the viewer`。
5. **ダークの夜の部屋**: 奥と手前の両方が夜の絵に切り替わり、人の絵は同じ。→ Task 2 のテスト `night swaps both room layers`。

---

### Task 1: 素材を組み立てる（部屋の奥・手前、人、正面の顔）

**Files:**
- Create: `tools/pixel-office/`（`build.py`、`sources/`（pixel-agents から取った PNG と `manifest.json` のうち使うものだけ）、`LICENSE-pixel-agents.txt`（MIT の全文）、`README.md`（取ったファイルの元のパスとコミット、Metro City の CC0、組み立て方、色の置き換え））
- Create: `apps/web/src/assets/office/`（`room-back-day.png`・`room-back-night.png`・`room-front-day.png`・`room-front-night.png`（768×624。手前は透明の重ね）、`crew-<id>-seat.png`（部屋の中の座った姿。タイピングの絵が素材にあれば 2 コマの横並び）、`crew-<id>-portrait.png`（正面向き。カードと確認画面に使う）、`paper.png`、`layout.json`、`README.md`）
- Delete: 2dPig の素材（`room-day.png`・`room-night.png`・前の `crew-*.png`）。使わなくなったものだけ。
- Test: `tools/pixel-office/` のスクリプトの自己検査（16 色だけ、重ねた絵が見本と一致）と、`apps/web` の単体テスト（`layout.json` の形）

**Interfaces:**
- 出発点: 見本を作ったスクリプトとダウンロード済みの素材が controller の作業場所にある（`/private/tmp/claude-501/-Users-shu-Documents------------------------/ef26cb46-de83-419f-bd11-d0669f81c452/scratchpad/pa-build/build.py`、`.../pa-assets/`）。これをリポジトリの `tools/pixel-office/` に移し、人を焼き込まずに層ごとに書き出すように直す。素材の取り直しは `gh api`（読むだけ。pixel-agents のコードを実行しない）。
- `layout.json`（アプリが読む座標。見本の `layout.json` と同じ値に、各層の画像名、人ごとの `seat` 画像の位置と大きさ、`portrait` の顔の切り抜き位置（確認画面の 42×36 の窓に顔が入る `faceTop`・`faceLeft`）、吹き出しの `tail`（`up` / `down`）を足す）。
- 書き出した奥＋人＋手前を重ねると、見本の `room-day.png`・`room-night.png` と画素単位で同じになる（同じでない画素が出たら、どこがなぜ違うかを報告し、見本の側を作り直して揃える）。

- [ ] **Step 1: 失敗する検査を書く**: `build.py --check` が、16 色だけ・重ねた絵と見本の一致・`layout.json` の必須の項目を確かめ、今は失敗する。
- [ ] **Step 2:** 失敗を確かめる。
- [ ] **Step 3:** 実装し、書き出す。
- [ ] **Step 4:** `build.py --check` と `cd apps/web && pnpm check && pnpm test` が通る（アプリはまだ前の座標で動いてよいが、壊れた import は残さない。消す素材を参照しているところは Task 2 で直すので、この Task では消さずに残してもよい）。
- [ ] **Step 5: Commit** `feat(web): build the island office art from pixel-agents (layers, crew, portraits)`

---

### Task 2: 部屋を差し替える

**Files:**
- Modify: `apps/web/src/app/office/room-layout.ts`（`layout.json` から作る）・`OfficeRoom.tsx`/`.css`・`CrewBubble.tsx`/`.css`・`RoomPaper.tsx`、`apps/web/src/assets/office/crew-sprites.ts`、`apps/web/src/app/order-review/StageProgress.tsx`・`ReviewSpeech.tsx`、`OfficePage.tsx`（素材の表記）
- Delete: 使わなくなった 2dPig の素材
- Modify: `apps/web/docs/spec/ui-spec.md` 3.1・`apps/web/docs/design/design-system.md` 5.4・`docs/superpowers/specs/2026-12-01-ui-visual-design.md`（追記）・`apps/web/src/assets/office/README.md`
- Test: `OfficeRoom.test.tsx`・`room-layout.test.ts`・`OrderReviewPage.test.tsx`・`e2e/contract/layout.spec.ts`

**Interfaces:**
- 部屋の高さ 624。重なりの順は 奥 → 人 → 手前 → 紙 → 吹き出し → 「動きを止める」。
- 吹き出し: `tail: 'down' | 'up'`。`up` の吹き出しは人の下に置き、しっぽを上辺に出す。
- 作業中の人のタイピング: 2 コマの絵があれば CSS の `steps(2)` の背景の切り替え（無ければ今の上下の小さな動き）。止める・動きを減らす設定で止まる。
- カードの縦並び・確認画面の顔は `portrait` を使う（照合係・在庫係も顔が見える）。
- 紙の置き場と番号札の予算（前のブランチの `paperTag.maxWidth` = 60 と机ごとの限り）を新しい座標で計算し直し、単体テストと E2E（札が人・パソコン・「!」に重ならず部屋の中に収まる）を通す。
- 画面の素材の表記: 「ドット絵素材: Pixel Agents（MIT）・Metro City by JIK-A-4（CC0）」（2dPig を使わなくなったら外す）。

- [ ] **Step 1: 失敗するテストを書く**: `bubbles below the crew point up`、`portraits face the viewer`、`night swaps both room layers`、重なりの順（DOM の順と `z-index`）、新しい座標での札の予算。
- [ ] **Step 2:** 失敗を確かめる。
- [ ] **Step 3:** 実装し、文書を直す。
- [ ] **Step 4:** `cd apps/web && pnpm check && pnpm test && pnpm test:e2e` が通る。自分で起動した Vite で Light / Dark・1440 / 1366 / 1280 / 760 / 390 の幅を撮って見比べ、見本と同じ見た目で吹き出しが重ならないことを確かめる。
- [ ] **Step 5: Commit** `feat(web): island office from pixel-agents in the AI office`

---

### Task 3: 確かめて、スクリーンショットを撮り直す

- [ ] **Step 1:** 本番相当のビルドで、全画面の Light / Dark・アクセシビリティツリー・コンソールエラー 0 件・Core Web Vitals、紙の移動の全フレーム（8 コマ、止めたとき・動きを減らす設定で途中が無い）を確かめる。
- [ ] **Step 2:** 手元の本物版（自分で起動した backend と Vite。エミュレータと 4310 の Vite は止めない）で、アップロードした注文の紙が島を回ることを確かめる。
- [ ] **Step 3:** `apps/web/docs/step-7/` のスクリーンショットを撮り直す（`office-live-after-upload.png` も）。
- [ ] **Step 4: Commit** `docs(web): island office screenshots`
