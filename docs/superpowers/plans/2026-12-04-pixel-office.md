# 受発注AI 画面 — ドット絵のAIオフィスと、アプリ全体の SWEETIE 16 化 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AIオフィス（`apps/web/src/app/office/`）の真ん中を、6枚の机のカードからドット絵の部屋1枚（係5人と課長が2列×3、各係の上に HTML の吹き出し）に作り替える。あわせて、アプリ全体の色を素材と同じ 16 色パレット（SWEETIE 16）に替え、枠と影を角ばった見た目にそろえる。

**Architecture:** 部屋とキャラはドット絵の画像（2dPig「Pixel Office」CC0 をもとにしたもの）を等倍で置き、吹き出し・状態のチップ・紙の番号はその上に HTML で重ねる。係の状態・吹き出しの文・紙の置き場所は、今の `deriveAgentStates`・`desk-text`・`paper-plan` から作る（データの入口は今の `useOrderSummaries` などのまま。架空データ版と本物版の両方で動く）。色は Primitive token に SWEETIE 16 を置き、Semantic token をそこから組み直す（コンポーネントは今どおり `--s-*` だけを参照する）。

**Tech Stack:** 今の画面と同じ（React 19、Vite、Motion for React、CSS の `@layer` と 2 層のトークン、Vitest、Playwright）。新しい依存は足さない。

**Spec:** 見本のモック（Design canvas `https://claude.ai/artifact/5dWuYaFqRbUoCUvhvdi3aw` の `project/Main.dc.html`。controller が `docs/superpowers/plans/pixel-office-mock/` に写しを置く）。画面の正本 `apps/web/docs/spec/ui-spec.md`（3.1 AIオフィス）、見た目の正本 `docs/superpowers/specs/2026-12-01-ui-visual-design.md`、トークンの指針 `apps/web/docs/design/design-system.md`。この計画で、見た目の指針のうち「太線と硬い影は使わない」「キャラクター・机・紙は自作のインライン SVG」は改める（Task 1・5 で文書も直す）。

**ブランチ:** `feat/pixel-office`（main の c19f8c7 から）。

## Global Constraints

- `apps/web/AGENTS.md`（= CLAUDE.md）の決まりをすべて守る: テスト駆動、`@layer base, global, layout, components, utilities, theme`、コンポーネントは `--s-*` と論理プロパティだけを参照（`--p-*` と生の値は `src/styles/tokens/` の外で使わない）、Baseline の外の機能はフォールバック＋`@supports`、ネイティブ HTML 要素、Motion の使い分け（場所の移動・出現・消滅は Motion、繰り返しの小さな動きは CSS アニメーション、Motion は位置・大きさ・透明度・回転だけ）、UI を変えたら `pnpm check` と `pnpm test:e2e`、Light / Dark・アクセシビリティツリー・コンソールエラー 0 件・Core Web Vitals の確認、動きは全フレームで確かめる。
- ドット絵は部屋とキャラ（と紙の絵）だけ。文字にドット風の書体は使わない。書体は今のトークン（`--s-font-family-display`・`--s-font-family-body`）のまま。
- 色は SWEETIE 16 の 16 色だけから取る: `#1a1c2c #5d275d #b13e53 #ef7d57 #ffcd75 #a7f070 #38b764 #257179 #29366f #3b5dc9 #41a6f6 #73eff7 #f4f4f4 #94b0c2 #566c86 #333c57`（半透明の重ね・幕は、この色に透明度を付けてよい）。**黄色（#ffcd75）とオレンジ（#ef7d57）は「確認待ち」（係の確認待ち、確認待ちの件数・パネル、確認が必要な箇所の印）だけに使う。**
- コントラストの検査（`e2e/contract/tokens.spec.ts`）は弱めない。通らなければ、16 色の中で割り当てを変える。係の色と状態の色の色相を 20° 以上離す検査も残す。
- ライトとダークの両方に対応する。ダークのときは夜の部屋の絵に切り替える（テーマの選択「OSに合わせる・ライト・ダーク」に従う）。
- 状態は色だけで伝えない: 状態のチップには必ずアイコンと文字を付ける。
- 紙が机から机へ移るのは、実際に係の間で受け渡し（注文の段階の変化）が起きたときだけ。紙には本物の受付番号（`#1041` など）を出す。
- 「動きを止める」ボタンで、紙の移動・タイピング・「!」の弾みを止められる。OS の「視差効果を減らす」（`prefers-reduced-motion: reduce`）にも従う。
- 部屋が入りきらない幅（部屋の幅 768px 未満）では、部屋の絵をやめて、係ごとのカード（キャラの絵＋吹き出しの中身）を縦一列に並べる。スマホの幅では、確認待ちのパネルを一番上に出す。
- 読み上げソフト向けに、係の状態はリスト（`<ul>`）にする。確認待ちが**増えたときだけ** `role="status"` で読み上げる（減ったとき・ほかの変化では読まない）。
- 部屋の絵は等倍（768×600）で、拡大・縮小しない（`image-rendering: pixelated`）。
- 素材の表記: 画面の下に「ドット絵素材: Pixel Office by 2dPig（CC0）」を出し、`apps/web/src/assets/office/` に出どころとライセンスを書いた README を置く。
- テストで本物の Firebase・API を呼ばない。架空のデータだけ。手元の確認で、すでに動いている Firebase エミュレータ（8080・9099・4400）と Vite（4310）は止めない（自分で起動したものだけ止める）。
- コミットの最後に `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## Review Focus

1. **注文が段階を飛んだ・一度に何件も動いた・画面を開き直した** → 紙は受け渡しが起きた分だけ動き、開いた直後や再接続では動かない（`paper-plan` の今の約束を保つ）。→ Task 3 のテスト `test: papers move only on real stage changes in the room`。
2. **「動きを止める」を押した直後に受け渡しが起きる・動きを減らす設定** → 紙は移動の途中を見せずに次の机へ置かれ、タイピングと「!」も止まる。→ Task 3 のテスト `pause stops paper travel and loops`。
3. **テーマを「ダーク」に固定し、OS はライト（またはその逆）** → 部屋の絵はテーマの選択に従う（OS ではなく）。→ Task 2 のテスト `room art follows the theme preference`。
4. **確認待ちが 2 → 3 → 2 → 3** → 読み上げは増えた 2 回だけ。→ Task 4 のテスト `announces only when the review count increases`。
5. **幅 767px と 768px の境、スマホの幅** → 767px では部屋の絵が消えてカードの縦並び、768px では部屋。スマホでは確認待ちのパネルが一番上。→ Task 4 の E2E `office layout at the room breakpoint and on phones`。

---

## ファイル構成（この計画で作る・変えるもの）

```
apps/web/
├── src/assets/office/                 部屋（昼・夜）、キャラ6人、紙の PNG と README（出どころ・CC0）（Task 2）
├── src/styles/tokens/primitives.css   SWEETIE 16 の Primitive（Task 1）
├── src/styles/tokens/semantic.css     Semantic の組み直し、枠・影・角丸（Task 1）
├── src/app/office/
│   ├── OfficeRoom.tsx / .css          部屋の絵と、係の状態のリスト（Task 2）
│   ├── CrewBubble.tsx                 吹き出し1つ（係名・状態のチップ・ひとこと）（Task 2）
│   ├── room-layout.ts                 机・キャラ・吹き出し・紙の座標（Task 2・3）
│   ├── RoomPaper.tsx                  部屋の上の紙（Task 3）
│   ├── use-motion-paused.ts           「動きを止める」の状態（Task 3）
│   ├── OfficePage.tsx / .css          並び替え・読み上げ・素材の表記（Task 4）
│   ├── TodayStats / ReviewQueuePanel / ActivityLog の .css   見た目（Task 4）
│   └── Desk.tsx・DeskScene.tsx・Desk.css・Paper.tsx       消す（Task 2・3）
├── src/app/shared/ui/StateChip.tsx    アイコン＋文字の状態のチップ（Task 2）
├── src/app/shared/ui/Character.tsx    確認画面もドット絵のキャラに替えて消す（Task 5）
└── docs/                              design-system.md・ui-spec.md・見た目の設計書の更新（Task 1・5）
```

---

### Task 1: アプリ全体の色を SWEETIE 16 にし、枠と影を角ばらせる

**Files:**
- Modify: `apps/web/src/styles/tokens/primitives.css`・`semantic.css`、ナビ・ボタンなど共有の部品の `.css`（`src/app/shell/`・`src/styles/components.css` ほか、トークンの置き換えで見た目が崩れるところだけ）
- Modify: `apps/web/docs/design/design-system.md`（5 章を SWEETIE 16 と角ばった見た目に書き直す）、`docs/superpowers/specs/2026-12-01-ui-visual-design.md`（5.1・5.2 に改めたことを追記）
- Test: `e2e/contract/tokens.spec.ts`（16 色だけから取っていることの検査を足す）、既存の単体テスト・E2E

**Interfaces:**
- Produces: `--p-color-sweetie-*`（16 色。名前は色の役割ではなく色名: `night #1a1c2c`, `plum #5d275d`, `red #b13e53`, `orange #ef7d57`, `yellow #ffcd75`, `lime #a7f070`, `green #38b764`, `teal #257179`, `navy #29366f`, `blue #3b5dc9`, `sky #41a6f6`, `cyan #73eff7`, `white #f4f4f4`, `silver #94b0c2`, `slate #566c86`, `ink #333c57`）。既存の Semantic token の名前はすべて残し、値をこの 16 色の `light-dark()` に組み直す。
- モックの対応（参考。コントラストの検査が通るように 16 色の中で調整してよい）: Light は 背景 `#e9eef3` 相当→16 色に無いので `white #f4f4f4`／面 `#ffffff`→`white`、文字 `night`、弱い文字 `slate`、枠 `night`、影 `night`、区切り `silver`、リンク `navy`、ナビ `ink`。Dark は 背景 `night`、面 `ink`、文字 `white`、弱い文字 `silver`（モックの `#c9d6e0` は 16 色に無い）、枠 `silver`、影 `#0e0f18`→`night`、区切り `slate`、リンク `cyan`、ナビ `navy`。状態: 作業中＝`blue`（文字 `white`）、確認待ち＝`orange`／面 `yellow`（文字 `night`）、完了＝`green`（文字 `night`）、待機＝`slate`／`silver`。危険＝`red`。
- 係の色（`--s-color-agent-*`。今は SVG のネクタイなどに使う。Task 5 のあとも検査のために残す）は、状態の色（`blue`・`orange`・`green`）と色相が 20° 以上離れる 16 色から選ぶ（例: `plum`・`red`・`teal`・`cyan`・`lime`・`sky` を試し、検査で確かめる）。
- 枠・影・角丸: `--s-radius-*` を 2〜4px に、`--s-shadow-*` を硬い影（`0 3px 0` と `0 4px 0`、色は影の Semantic token）に、カード・パネルの枠を `--s-border-width-thick`（2px 相当）に。新しい Semantic token が要れば足す（例: `--s-color-shadow`、`--s-shadow-hard-sm`・`--s-shadow-hard-md`）。
- `--s-color-highlight*`（確認が必要な箇所の黄色）と `--s-color-warning*` は黄色・オレンジから取る（確認待ちの意味なので可）。それ以外の Semantic token に黄色・オレンジを使わない。

- [ ] **Step 1: 失敗するテストを書く**: `tokens.spec.ts` に「`--s-color-*` の値（Light と Dark）が 16 色（またはその透明度違い）のどれかである」検査と、「黄色・オレンジを使ってよい token は `state-waiting*`・`warning*`・`highlight*` とナビの確認待ちのバッジだけ」の検査を足す。
- [ ] **Step 2:** `pnpm test:e2e --grep @contract` で失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。ログイン・AIオフィス・確認待ち・注文の確認・注文一覧・品番マスタ・設定を Light / Dark で開き、文字が読めない・枠が消えたところが無いことを確かめる（スクリーンショットは Task 6 でまとめて撮る）。
- [ ] **Step 5: Commit** `feat(web): SWEETIE 16 palette and hard-edged surfaces across the app`

---

### Task 2: ドット絵の部屋と、係の状態のリスト

**Files:**
- Create: `apps/web/src/assets/office/`（`room-day.png`・`room-night.png`・`crew-intake.png`・`crew-extraction.png`・`crew-matching.png`・`crew-allocation.png`・`crew-reply.png`・`crew-manager.png`・`paper.png`、`README.md`）
- Create: `src/app/office/OfficeRoom.tsx`・`OfficeRoom.css`・`CrewBubble.tsx`・`room-layout.ts`、`src/app/shared/ui/StateChip.tsx`（と `.css`）
- Modify: `src/app/office/OfficePage.tsx`
- Delete: `src/app/office/Desk.tsx`・`DeskScene.tsx`・`Desk.css`（`Paper.tsx` は Task 3 で置き換える）
- Test: `OfficeRoom.test.tsx`・`StateChip.test.tsx`・`OfficePage.test.tsx`

**Interfaces:**
- 素材: controller が `docs/superpowers/plans/pixel-office-mock/assets/` にモックのアセットを保存しておく（ファイル名と役割の対応表付き）。ワークスペース直下の `PixelOffice/`（2dPig の元素材、CC0）と見比べて、同じ素材から作られたものであることを確かめ、README に「2dPig『Pixel Office』（CC0）をもとに、部屋の並べ替えと夜の色替えをした」旨と CC0 のリンクを書く。
- `room-layout.ts`: モックの座標をそのまま持つ（部屋 768×600、吹き出しの位置 `p1`〜`p6`、キャラの位置と大きさ、紙の置き場所）。係の並びは 上段 左から 受付係・読取係・照合係、下段 在庫係・回答係・課長（モックどおり）。
- `OfficeRoom`: props は `agents: AgentState[]`、`manager: DeskView`（今の `managerDesk` の値）、`onSelectAgent(state)`、`onSelectManager()`、`dark: boolean`、`paused: boolean`（Task 3 で使う）。中身:
  - 部屋の絵（`dark` で夜の絵）とキャラの絵は `alt=""`（飾り）。作業中のキャラはモックの `typing`、確認待ちの机の上に「!」（`bounce`）。どちらも CSS アニメーション。
  - `<ul aria-label="係の状態">` の中に `CrewBubble` を 6 つ。吹き出しは、係名（今の机と同じく押せるボタン: 確認待ちの係は確認画面へ、ほかは係の注文の一覧のダイアログ、課長は `/reviews`）、`StateChip`、ひとこと（`desk-text`）、「ほか N 件」。確認待ちの吹き出しは黄色の面と太い枠（モックの `p3`・`p6`）。
  - 部屋の幅（コンテナの幅）が 768px 未満では、部屋の絵・キャラ・紙・吹き出しのしっぽを消し、吹き出しをキャラの絵付きのカードとして縦一列に並べる（Container Queries。モックの `@container room`）。
- `StateChip({ status })`: 作業中＝点3つ、確認待ち＝「!」、完了＝チェック、待機＝横線のアイコン（インライン SVG、`aria-hidden`）＋`agentStatusLabels` の文字。色は状態の Semantic token。
- 夜の絵への切り替えは、テーマの選択（`useAppState().theme`: `system`・`light`・`dark`）と OS の設定から、実際に効いている配色を求めて決める（OS の変化にも追従する。`matchMedia` を `useSyncExternalStore` で受けるなど）。

- [ ] **Step 1: 失敗するテストを書く**: 6 人がリストの項目として係名・状態の文字・ひとことで読める、確認待ちの係のボタンで確認画面へ、ほかの係でダイアログ、課長で `/reviews`、`StateChip` が状態ごとにアイコンと文字を出す、`room art follows the theme preference`（テーマ「ダーク」・OS ライトで夜の絵、テーマ「OSに合わせる」で OS に従う）。
- [ ] **Step 2:** `pnpm test` で失敗を確かめる。
- [ ] **Step 3:** 実装する（`Desk.tsx`・`DeskScene.tsx`・`Desk.css` を消す）。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: Commit** `feat(web): pixel-art office room with the crew as a status list`

---

### Task 3: 部屋の上を移る紙と、「動きを止める」

**Files:**
- Create: `src/app/office/RoomPaper.tsx`・`use-motion-paused.ts`
- Modify: `OfficeRoom.tsx`・`room-layout.ts`・`paper-plan.ts`（必要なら）・`use-paper-placements.ts`、`src/app/app-state.tsx`（「動きを止める」を覚える場所に使うなら）
- Delete: `src/app/office/Paper.tsx`
- Test: `OfficeRoom.test.tsx`・`paper-plan.test.ts`・`use-motion-paused.test.ts`

**Interfaces:**
- 紙の置き場所は今の `usePaperPlacements(summaries)`（`paper-plan.ts`）が決める。机ごとの紙の座標は `room-layout.ts` に持つ（同じ机に何枚もあるときはモックの課長の机のように少しずらして重ねる。1 机あたりの上限は今の `paperLimit`）。
- `RoomPaper`: 紙の絵（`paper.png`）と受付番号のタグ（`#1041`）。Motion の `layoutId`（今の `Paper.tsx` と同じ考え方）で机から机へ移る。動きはモックの「8 コマで進む」見た目（Motion の `ease` に段階の関数を渡す。長さは今の `hopSeconds`・`waypointSeconds` を使う）。紙そのものは `aria-hidden`（状態はリストで読める）。
- `useMotionPaused()`: 「動きを止める」の状態。`localStorage` に覚え、次に開いたときも同じにする。止めているときは、紙は移動の途中を見せずに次の机へ置かれ（`duration: 0`）、タイピングと「!」の CSS アニメーションも止まる（`data-paused` などで CSS の `animation: none`）。`prefers-reduced-motion: reduce` のときも同じ（アプリの根元の `MotionConfig reducedMotion="user"` と `utilities.css` の一括停止が効くことを確かめる）。
- 「動きを止める」ボタン: 部屋の右上（モックの `.pause`）、`<button aria-pressed>`、文字「動きを止める」。カードの縦並びのときは絵が無いので出さない。

- [ ] **Step 1: 失敗するテストを書く**: `papers move only on real stage changes in the room`（開いた直後・再購読では動かない、受け渡しで 1 回動く、段階を飛ぶと経由する）、紙に受付番号が出る、`pause stops paper travel and loops`（押すと `aria-pressed="true"`、紙の移動が 0 秒、ループのクラスが外れる、次に開いても止まったまま）、動きを減らす設定で同じ。
- [ ] **Step 2:** `pnpm test` で失敗を確かめる。
- [ ] **Step 3:** 実装する（`Paper.tsx` を消す）。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。手元（架空データ版、自分で起動した Vite）で受け渡しを起こし、AGENTS.md の手順で紙の位置を全フレーム記録して、途切れずに 8 コマで移ることと、止めたときに途中のフレームが無いことを確かめる。
- [ ] **Step 5: Commit** `feat(web): papers hop between desks in the room, with a pause control`

---

### Task 4: 数字の帯・確認待ち・活動ログの見た目、並び順、読み上げ

**Files:**
- Modify: `src/app/office/OfficePage.tsx`・`OfficePage.css`・`TodayStats.css`・`SidePanel.css`（確認待ち・活動ログ）、必要なら `TodayStats.tsx`・`ReviewQueuePanel.tsx`・`ActivityLog.tsx`
- Test: `OfficePage.test.tsx`、`e2e/`（AIオフィスの E2E に足す）

**Interfaces:**
- 中身と振る舞いは今のまま（`statItems`・`reviewItems`・`activityEntries`）。見た目をモックに合わせる: 数字の帯は 2px の枠と硬い影の 1 本の帯で、区切りは点線、確認待ちの区画だけ黄色の面（件数が 0 のときは普通の面）。確認待ちのパネルは見出し「確認待ち N件」、行は受付番号（リンクの色・下線）・取引先・待ち時間（長いものは強調の色）と理由、「確認を始める」ボタン。活動ログは 時刻・係名・文 の 3 列。
- 並び: 広い幅は 部屋｜右に確認待ちと活動ログ。スマホの幅（モックの `max-width: 759px` 相当。トークンとコンテナの考え方に合わせて決める）では、確認待ち → 部屋（カードの縦並び）→ 活動ログ。DOM の順は読む順を保ち、見た目の並び替えは CSS で（読み上げの順と見た目がずれすぎないよう、確認待ちを DOM でも先に置く案を優先して検討する）。
- 読み上げ: `<p role="status" class="visually-hidden">` に、確認待ちが増えたときだけ「照合係が #1042 の確認をお願いしました」のような文を入れる（増えた注文の係と受付番号。複数増えたら「確認待ちが N 件増えました」）。減ったとき・ほかの変化では文を変えない。
- 画面の下に「ドット絵素材: Pixel Office by 2dPig（CC0）」。

- [ ] **Step 1: 失敗するテストを書く**: `announces only when the review count increases`（2 → 3 → 2 → 3 で 2 回だけ）、素材の表記がある、`office layout at the room breakpoint and on phones`（E2E: 767px でカード、768px で部屋、390px で確認待ちが部屋より上）。
- [ ] **Step 2:** 失敗を確かめる。
- [ ] **Step 3:** 実装する。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: Commit** `feat(web): office side panels match the pixel office, phone order and review announcements`

---

### Task 5: 確認画面のキャラもドット絵にし、文書をそろえる

**Files:**
- Modify: `src/app/order-review/ReviewSpeech.tsx`・`StageProgress.tsx`（と `.css`）
- Delete: `src/app/shared/ui/Character.tsx`（と `.css`、使われなくなった `--s-color-office-*` などの token）
- Modify: `apps/web/docs/spec/ui-spec.md`（3.1 AIオフィスを部屋の絵・リスト・紙・「動きを止める」・縦並び・読み上げに書き直す）、`apps/web/docs/design/design-system.md` 5.4（絵はドット絵の PNG）、`docs/superpowers/specs/2026-12-01-ui-visual-design.md`（追記）
- Test: 確認画面の既存テスト

**Interfaces:**
- 確認画面で係のせりふの横に出していた SVG のキャラを、同じ係のドット絵（`src/assets/office/crew-*.png`、等倍か整数倍、`alt=""`）に替える。表情の出し分け（`mood`）は無くなるので、状態は文字とチップで伝える。
- 使われなくなった Semantic token を消すときは、`tokens.spec.ts` の「ある」検査に載っているもの（状態の色・係の色・書体）は消さない。

- [ ] **Step 1: 失敗するテストを書く**: 確認画面のせりふにドット絵のキャラ（飾り）が出る、`Character` を読み込むファイルが無い。
- [ ] **Step 2:** 失敗を確かめる。
- [ ] **Step 3:** 実装し、文書を直す。
- [ ] **Step 4:** `pnpm check && pnpm test && pnpm test:e2e` が通る。
- [ ] **Step 5: Commit** `feat(web): pixel crew on the review screen and docs for the pixel office`

---

### Task 6: 確かめて、スクリーンショットを残す

**Files:**
- Create: `apps/web/docs/step-7/`（`screenshot-light.png`・`screenshot-dark.png`、狭い幅と確認画面のもの）

- [ ] **Step 1:** 自分で起動した Vite（架空データ版）で、AIオフィス・確認待ち・注文の確認・注文一覧・品番マスタ・設定・ログインを Light / Dark で開き、アクセシビリティツリー（係の状態がリストで読める、チップの文字、ボタンの名前）、コンソールエラー 0 件、Core Web Vitals を確かめる。`chrome-devtools` MCP が無ければ Playwright で代える（報告に書く）。
- [ ] **Step 2:** 紙の移動を全フレームで確かめる（Task 3 の記録を本番相当のビルドでもう一度）。「動きを止める」と動きを減らす設定で途中のフレームが無いこと。
- [ ] **Step 3:** 本物版（`pnpm dev:local`、手元の backend とエミュレータ）でも AIオフィスを開き、アップロードした注文で紙が移ることを確かめる（エミュレータと 4310 の Vite は止めない）。
- [ ] **Step 4:** `apps/web/docs/step-7/` にスクリーンショットを保存し、`pnpm step:technologies` を見て報告に使う。
- [ ] **Step 5: Commit** `docs(web): pixel office screenshots`
