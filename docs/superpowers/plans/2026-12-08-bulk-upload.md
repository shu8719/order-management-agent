# 注文書のまとめてアップロード Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「注文書をアップロード」ダイアログで複数のファイルを一度に選び（ドラッグ＆ドロップ可）、今の `POST /documents` に 1 枚ずつ順に送り、ファイルごとの結果とまとめを出す。

**Architecture:** 画面だけの変更。純粋なロジック（選んだファイルから一覧を作る・まとめを数える）を `shared/domain/upload-batch.ts` に置き、`UploadDialog` が 1 枚ずつ `dataSource.uploadDocument(file)` を await する。サーバー・契約・データの入口（`DataSource`）は変えない。

**Tech Stack:** React 19 + TypeScript、Vitest + Testing Library + user-event、CSS `@layer components` と Semantic token。

**Spec:** `docs/superpowers/specs/2026-12-08-bulk-upload-design.md`（画面の表記は `apps/web/docs/spec/ui-spec.md` の「アップロード」節）

## Global Constraints

- 作業は `apps/web/` の中だけ。`src/app/shared/contract/` は手で編集しない。サーバー（`services/`）は変えない。
- 1 回に送れるのは 50 枚まで（`maxBatchFiles = 50`）。51 枚以上なら 1 枚も送らず、`一度に送れるのは 50 件までです（{n} 件選ばれています）` を出す。
- 送るのは 1 枚ずつ順番（並列にしない）。順番は選んだ順。
- 送る前の確認は今の `checkUploadFile`（種類・空・20MB）。断ったファイルは送らず、理由は `uploadRejectMessages[code]` の文。残りは送る。
- 各行の状態の文（そのまま使う）: `待機中` / `送信中…` / `受け付けました（#{receiptNo}）` / `この注文書はすでに受信しています` ＋リンク `#{receiptNo} の確認画面へ`（`/orders/{orderId}/review`）/ `uploadRejectMessages[code]` / `この操作の権限がありません`（`forbiddenMessage`）/ `送れませんでした。通信を確かめてください` / `送っていません`。
- まとめの文: `{total}件中 {received}件受付、{duplicate}件重複、{failed}件送れず`。未送信が 1 件以上なら末尾に `、{notSent}件未送信`。まとめだけを `aria-live="polite"` の中に出し、行ごとの状態は live にしない。
- 403（`ForbiddenError`）が返ったら残りを送らず `送っていません` にする。理由の分からないエラーはその 1 枚を `送れませんでした…` にして残りを続ける。
- 送信中は「中止」で残りを止める（今送っている 1 枚は終わるまで待つ）。送信中は「閉じる」と「送信」とファイル選択を無効にし、Esc（`cancel`）を `preventDefault` する。それでも閉じられたら（ブラウザが cancel を強制した場合）、残りを止め、閉じた後に届いた結果は画面に反映しない。
- ファイルを選び直すと一覧とまとめは新しい選択に置き換わる。ダイアログを閉じると空に戻る（今の `onClose` の挙動）。
- 1 枚だけのときも同じ一覧の画面。
- 単体テストは `getByRole` / `getByLabelText` / `getByText` で取り、操作は user-event（ドロップだけは user-event に無いので `fireEvent.drop`）。
- CSS は `@layer components` 内、`var(--s-*)` と論理プロパティだけ。UI を書く前に `pnpm dlx modern-web-guidance@1.0.2 search` でドロップ領域と一覧のパターンを確かめる。
- ボタンの文言: `送信` / `中止` / `閉じる`。ファイル入力のラベルは今の `注文書のファイル`（`multiple` を付ける）。注記は `PDF・PNG・JPEG・TIFF、1 ファイル 20MB・30 ページまで、一度に 50 件まで`。

## Review Focus

1. 同じファイルを 1 回の選択に 2 つ入れる → 2 つ目は `この注文書はすでに受信しています` とリンク（fixture は `name:size` で重複判定）。Task 2 のテスト。
2. 途中の 1 枚が理由不明のエラー → その行だけ `送れませんでした。通信を確かめてください`、後ろの行は送られる。Task 2 のテスト。
3. 途中で 403 → 以降は送られず `送っていません`、まとめに `、N件未送信`。Task 2 のテスト。
4. 送り終わった後に選び直す → 前の一覧とまとめが消え、新しい行が `待機中`。Task 2 のテスト。
5. 送信中に Esc／閉じる → 閉じない。中止してから閉じて開き直すと空。強制的に閉じられても、閉じた後の結果が次に開いた画面に出ない。Task 3 のテスト。

---

### Task 1: 一覧とまとめの純粋ロジック

**Files:**
- Create: `apps/web/src/app/shared/domain/upload-batch.ts`
- Test: `apps/web/src/app/shared/domain/upload-batch.test.ts`

**Interfaces:**
- Consumes: `checkUploadFile`, `UploadRejectCode`（`./upload`）
- Produces:
  ```ts
  export const maxBatchFiles = 50;
  export type BatchItemStatus =
    | { readonly kind: 'waiting' }
    | { readonly kind: 'sending' }
    | { readonly kind: 'received'; readonly receiptNo: number }
    | { readonly kind: 'duplicate'; readonly receiptNo: number; readonly orderId: string }
    | { readonly kind: 'rejected'; readonly code: UploadRejectCode }
    | { readonly kind: 'forbidden' }
    | { readonly kind: 'failed' }
    | { readonly kind: 'notSent' };
  export interface BatchItem { readonly id: number; readonly file: File; readonly status: BatchItemStatus }
  export interface BatchSummary { readonly total: number; readonly received: number; readonly duplicate: number; readonly failed: number; readonly notSent: number }
  export function createBatch(files: readonly File[]): BatchItem[];
  export function summarizeBatch(items: readonly BatchItem[]): BatchSummary;
  export function batchSummaryText(summary: BatchSummary): string;
  ```
  （`receiptNo` の型は `DocumentUploadResponse['receipt_no']` に合わせる。number でなければその型を使う）

- [ ] **Step 1: 失敗するテストを書く**

```ts
describe('createBatch', () => {
  it('選んだ順に id を振り、送れるものは waiting、だめなものは理由つきで rejected にする', () => {
    const items = createBatch([pdf('a.pdf'), new File(['x'], 'b.docx', { type: 'application/msword' }), pdf('c.pdf', 0)]);
    expect(items.map((i) => [i.id, i.file.name, i.status])).toEqual([
      [0, 'a.pdf', { kind: 'waiting' }],
      [1, 'b.docx', { kind: 'rejected', code: 'unsupported_type' }],
      [2, 'c.pdf', { kind: 'rejected', code: 'empty' }],
    ]);
  });
});
describe('summarizeBatch', () => {
  it('受付・重複・送れず (rejected/forbidden/failed)・未送信 (waiting/sending/notSent) を数える', () => {
    // received 2, duplicate 1, rejected 1, forbidden 1, failed 1, notSent 1, waiting 1 の 8 件
    expect(summarizeBatch(items)).toEqual({ total: 8, received: 2, duplicate: 1, failed: 3, notSent: 2 });
  });
});
describe('batchSummaryText', () => {
  it('未送信が 0 なら末尾を付けない', () => {
    expect(batchSummaryText({ total: 10, received: 8, duplicate: 1, failed: 1, notSent: 0 })).toBe('10件中 8件受付、1件重複、1件送れず');
  });
  it('未送信があれば末尾に付ける', () => {
    expect(batchSummaryText({ total: 5, received: 2, duplicate: 0, failed: 1, notSent: 2 })).toBe('5件中 2件受付、0件重複、1件送れず、2件未送信');
  });
});
```

- [ ] **Step 2: 失敗を確かめる** — Run: `pnpm --dir apps/web exec vitest run src/app/shared/domain/upload-batch.test.ts` / Expected: FAIL（モジュールが無い）
- [ ] **Step 3: `upload-batch.ts` を書く**（`createBatch` は `checkUploadFile` の結果で waiting / rejected を決める）
- [ ] **Step 4: 通ることを確かめる** — 同じコマンドで PASS
- [ ] **Step 5: Commit** — `git add apps/web/src/app/shared/domain/upload-batch.* && git commit -m "feat(web): upload batch model"`

### Task 2: 複数選択・順番に送る・一覧とまとめ

**Files:**
- Modify: `apps/web/src/app/shell/UploadDialog.tsx`
- Create: `apps/web/src/app/shell/UploadBatchList.tsx`（行の一覧。状態ごとの文とリンク）
- Modify: `apps/web/src/app/shell/UploadDialog.css`（一覧の見た目）
- Test: `apps/web/src/app/shell/UploadDialog.test.tsx`（今のテストを新しい表記に直し、足す）

**Interfaces:**
- Consumes: Task 1 の `createBatch` / `summarizeBatch` / `batchSummaryText` / `maxBatchFiles` / `BatchItem`。`dataSource.uploadDocument(file): Promise<DocumentUploadResponse>`、`ForbiddenError`、`UploadRejectedError`（`../shared/data/data-source`）。
- Produces: `UploadBatchList({ items, onNavigate }: { items: readonly BatchItem[]; onNavigate: () => void })` — `<ol>` で 1 行 = ファイル名＋状態の文。重複行のリンクを押すと `onNavigate`（= ダイアログを閉じる）。

- [ ] **Step 1: 失敗するテストを書く**（`openUpload()` は今の helper を使う。`user.upload(input, [f1, f2, …])` で複数を渡す）
  - `複数のファイルを選んで送ると、選んだ順に 1 枚ずつ送り、行ごとに「受け付けました（#N）」とまとめを出す`: 3 枚 → `uploadDocument` が 3 回、呼ばれた順のファイル名が `['a.pdf','b.pdf','c.pdf']`。一覧の 3 行（`within(dialog.getByRole('list'))` の `listitem`）に `a.pdf` と `受け付けました（#` を含む。まとめ `3件中 3件受付、0件重複、0件送れず` が出る。
  - `1 枚目を送り終えるまで 2 枚目を送らない`: `uploadDocument` を、解決を外から制御できる Promise を返す mock にし、1 回目が未解決の間は呼び出しが 1 回であることを確かめる。
  - `選んだ直後は各行が「待機中」、だめなファイルはその場で理由を出す`: `a.pdf` と `b.docx` → 行に `待機中` と `この形式のファイルは受け付けられません…`。送ると `uploadDocument` は 1 回だけ、まとめ `2件中 1件受付、0件重複、1件送れず`。
  - `51 件選ぶと 1 枚も送らず「一度に送れるのは 50 件までです（51 件選ばれています）」を出す`。
  - `同じファイルを 2 つ入れると、2 つ目は「この注文書はすでに受信しています」とリンクを出す`（Review Focus 1）: リンク `#N の確認画面へ` を押すと `router.state.location.pathname` が `/orders/upload-N/review`。
  - `途中の 1 枚が理由不明のエラーでも、その行だけ「送れませんでした。通信を確かめてください」にして残りを送る`（Review Focus 2）: `mockRejectedValueOnce(new Error('network'))` 後は本物の実装に戻す。
  - `403 が返ったら残りを送らず「送っていません」、まとめに未送信の数を出す`（Review Focus 3）: 3 枚の 2 枚目で `ForbiddenError` → 呼び出しは 2 回、行 2 に `この操作の権限がありません`、行 3 に `送っていません`、まとめ `3件中 1件受付、0件重複、1件送れず、1件未送信`。
  - `送り終わってから選び直すと、前の一覧とまとめが消える`（Review Focus 4）。
  - `何も選ばずに送信すると「ファイルを選んでください」`（今の挙動を保つ）。
  - `まとめだけが aria-live の中にあり、一覧は live でない`: まとめの要素の祖先に `aria-live="polite"` があり、`list` の祖先には無い。
  - 今ある 6 件のテストは、`注文書を受け付けました（#N）` → 行の `受け付けました（#N）`、エラー文 → 行の文、へ直す（403・種類違い・20MB・30 ページ・重複のテストは残す）。
- [ ] **Step 2: 失敗を確かめる** — Run: `pnpm --dir apps/web exec vitest run src/app/shell/UploadDialog.test.tsx` / Expected: 新しいテストが FAIL
- [ ] **Step 3: 実装する**
  - input に `multiple`。`onChange` で `files` が 50 件を超えたら items を空にして上限の文を出し、そうでなければ `createBatch` で items を置き換える。
  - 送信: waiting の行を上から順に `sending` → `await uploadDocument(file)` → 結果で状態を更新。`ForbiddenError` なら以降の waiting を `notSent` にして終える。`UploadRejectedError` は `rejected`、それ以外の例外は `failed` にして続ける。
  - 送信中は `送信` とファイル入力を `disabled`。終わったら `batchSummaryText(summarizeBatch(items))` を live 領域に出す。
  - 注記を Global Constraints の文に変える。
- [ ] **Step 4: 通ることを確かめる** — 同じコマンドで PASS、続けて `pnpm --dir apps/web test` 全体も PASS
- [ ] **Step 5: Commit** — `git commit -m "feat(web): upload several order documents at once"`

### Task 3: 中止と、送信中に閉じさせない

**Files:**
- Modify: `apps/web/src/app/shell/UploadDialog.tsx`
- Test: `apps/web/src/app/shell/UploadDialog.test.tsx`

**Interfaces:**
- Consumes: Task 2 の送信ループ。
- Produces: 送信中だけ出る `中止` ボタン。送信ループは「実行の番号」（`useRef<number>`）を持ち、中止・閉じるで番号を進め、番号が変わったら以降の送信も state 更新もしない（今送っている 1 枚の結果は、中止なら反映し、閉じた後なら捨てる）。

- [ ] **Step 1: 失敗するテストを書く**
  - `送信中に「中止」を押すと、今の 1 枚は終わるまで待ち、残りは「送っていません」になる`: 制御できる Promise で 1 枚目を保留 → `中止` → 1 枚目を解決 → 呼び出しは 1 回、行 1 `受け付けました`、行 2・3 `送っていません`、まとめに `、2件未送信`。
  - `送信中は「閉じる」が押せず、Esc でも閉じない`（Review Focus 5）: 保留中に `閉じる` が `disabled`、`user.keyboard('{Escape}')` の後もダイアログが開いている。
  - `送信中でないときは「中止」を出さない`。
  - `閉じられてから届いた結果は、次に開いたダイアログに出ない`（Review Focus 5）: 保留中に `dialog` 要素の `close()` を直接呼ぶ（ブラウザの強制 close の代わり）→ 保留を解決 → 開き直すと一覧が無い、`uploadDocument` はそれ以上呼ばれない。
- [ ] **Step 2: 失敗を確かめる** — 同じテストファイルを実行して FAIL
- [ ] **Step 3: 実装する** — `<dialog onCancel>` で送信中は `preventDefault`。`onClose` で実行番号を進めて状態を初期化。
- [ ] **Step 4: 通ることを確かめる** — PASS、全体の `pnpm --dir apps/web test` も PASS
- [ ] **Step 5: Commit** — `git commit -m "feat(web): stop a bulk upload and keep the dialog open while sending"`

### Task 4: ドラッグ＆ドロップ・見た目・仕様の更新・画面での確認

**Files:**
- Modify: `apps/web/src/app/shell/UploadDialog.tsx`、`apps/web/src/app/shell/UploadDialog.css`
- Modify: `apps/web/docs/spec/ui-spec.md`（150 行目付近の「アップロード」節）
- Test: `apps/web/src/app/shell/UploadDialog.test.tsx`

**Interfaces:**
- Consumes: Task 2 の「ファイルを選んだとき」の処理（同じ関数をドロップでも呼ぶ）。

- [ ] **Step 1: 失敗するテストを書く**
  - `ファイル選択の欄にファイルをドロップすると、選んだときと同じく一覧に入る`: `fireEvent.drop(dropZone, { dataTransfer: { files: [pdf('a.pdf'), pdf('b.pdf')] } })`（`dropZone` は `注文書のファイル` の入力を含む領域。`getByLabelText('注文書のファイル').closest(...)` ではなく、領域に `role="group"` と名前 `注文書のファイル（ドロップでも追加できます）` を付けて `getByRole('group', …)` で取る）→ 2 行 `待機中`。
  - `送信中のドロップは無視する`。
- [ ] **Step 2: 失敗を確かめる**
- [ ] **Step 3: 実装する** — `onDragOver` で `preventDefault`（ドロップを受ける）、ドラッグ中だけ枠を強調するクラス、`onDrop` で `dataTransfer.files` を選択と同じ関数へ。一覧は行が増えたら欄の中でスクロール（`max-block-size` と `overflow-y: auto`、トークンで）。色・余白・枠は `var(--s-*)`。書く前に `pnpm dlx modern-web-guidance@1.0.2 search "drag and drop file input"` と `"scrollable list in dialog"` を確かめる。
- [ ] **Step 4: 仕様を直す** — `ui-spec.md` の「アップロード」節に、複数選択・ドロップ・50 件まで・1 枚ずつ順番・行ごとの状態の文・まとめの文・中止・送信中は閉じない、を Global Constraints の文言どおりに足す。
- [ ] **Step 5: 確かめる**
  - Run: `pnpm --dir apps/web test` → PASS。`pnpm --dir apps/web check` → PASS。`pnpm --dir apps/web test:e2e` → PASS。
  - `pnpm --dir apps/web exec vite --port 4310`（fixture）を Chrome DevTools MCP で開き、Light / Dark で 12 枚を選んで送り、一覧・まとめ・スクロール・重複リンク・中止を見る。アクセシビリティツリーで一覧とまとめの読み上げを、コンソールエラー 0 件を確かめる。確認後はページを `about:blank` にし、dev server を止める。
- [ ] **Step 6: Commit** — `git commit -m "feat(web): drop order documents into the upload dialog"`
