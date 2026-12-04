import { createApiClient } from '../live/api-client';
import type { DocSnapshot, FirestoreQuery, FirestoreReader } from '../live/firestore-reader';
import type { Session } from '../live/session';
import {
  InvalidEditError,
  ImportConflictError,
  InvalidRowsError,
  InviteError,
  LastAdminError,
  NothingToExportError,
  OrderStateError,
  UploadRejectedError,
  VersionConflictError,
  type OrderSummary,
  type Stats,
} from './data-source';
import { createLiveDataSource } from './live-data-source';

function noop() {
  // 何もしない (購読の解除や、渡された値を使わない購読)
}

const session: Session = {
  uid: 'u1',
  displayName: '佐藤 花子',
  role: 'approver',
  tenantId: 't1',
  tenantName: 'サンプル精工株式会社',
};

// 2026-12-02 10:00 (東京)
const now = () => Temporal.Instant.from('2026-12-02T01:00:00Z');

type Handler = (request: Request) => Response | Promise<Response>;

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

/** Firestore の購読を差し替える。張られたクエリを覚え、テストから文書を流す */
function fakeReader() {
  const queries: { query: FirestoreQuery; push: (docs: DocSnapshot[]) => void; closed: boolean }[] =
    [];
  const docs: { path: string; push: (data: Record<string, unknown> | null) => void }[] = [];
  const reader: FirestoreReader = {
    watchQuery(query, onDocs) {
      const entry = { query, push: onDocs, closed: false };
      queries.push(entry);
      return () => {
        entry.closed = true;
      };
    },
    watchDoc(path, onDoc) {
      docs.push({ path, push: onDoc });
      return noop;
    },
  };
  return { reader, queries, docs };
}

function setup(handler: Handler = () => json({})) {
  const requests: Request[] = [];
  const api = createApiClient({
    baseUrl: 'https://api.example.com',
    fetch: async (request) => {
      requests.push(request.clone());
      return handler(request);
    },
  });
  const firestore = fakeReader();
  const source = createLiveDataSource({ session, api, firestore: firestore.reader, now });
  return { source, requests, firestore };
}

function summaryDoc(receiptNo: number, receivedAt: string, status = 'processing') {
  return {
    receiptNo,
    customerName: '東山製作所',
    receivedAt,
    source: 'upload',
    lineCount: 3,
    amount: null,
    stage: 'extraction',
    status,
    progressText: null,
    reviewReason: null,
    updatedAt: receivedAt,
    batchApprovable: false,
    version: 2,
  };
}

const apiSummary = {
  id: 'o1',
  receipt_no: 1042,
  customer_name: '東山製作所',
  received_at: '2026-12-02T00:30:00Z',
  source: 'upload',
  line_count: 3,
  amount: 48600,
  stage: 'matching',
  status: 'needs_review',
  progress_text: null,
  review_reason: '品番が決まらない',
  updated_at: '2026-12-02T00:40:00Z',
  batch_approvable: false,
  version: 4,
};

const counts = { all: 9, processing: 2, review: 1, confirmed: 4, rejected: 1, failed: 1 };

describe('本物版の入口: 利用者', () => {
  it('ログイン中の利用者は、トークンから読んだ役割と会社を返す', () => {
    expect(setup().source.getCurrentUser()).toBe(session);
  });
});

describe('本物版の入口: Firestore の購読', () => {
  it('注文の要約は、進行中の注文と今日の注文の 2 つのクエリを合わせ、新しい順に渡す', () => {
    const { source, firestore } = setup();
    const received: (readonly OrderSummary[])[] = [];
    const unsubscribe = source.subscribeOrderSummaries((value) => received.push(value));
    const [active, today] = firestore.queries;
    expect(active!.query).toEqual({
      collection: 'tenants/t1/orderSummaries',
      where: ['status', 'in', ['queued', 'processing', 'needs_review', 'awaiting_approval']],
    });
    expect(today!.query).toEqual({
      collection: 'tenants/t1/orderSummaries',
      where: ['receivedAt', '>=', '2026-12-01T15:00:00Z'],
    });
    active!.push([{ id: 'a', data: summaryDoc(1001, '2026-11-30T05:00:00Z', 'needs_review') }]);
    today!.push([
      { id: 'a', data: summaryDoc(1001, '2026-11-30T05:00:00Z', 'needs_review') },
      { id: 'b', data: summaryDoc(1002, '2026-12-02T00:10:00Z', 'confirmed') },
    ]);
    expect(received.at(-1)!.map((s) => [s.id, s.receiptNo, s.status])).toEqual([
      ['b', 1002, 'confirmed'],
      ['a', 1001, 'needs_review'],
    ]);
    unsubscribe();
    expect(firestore.queries.every((q) => q.closed)).toBe(true);
  });

  it('1 件の変更が 2 つのクエリから届いても、同じ中身なら 2 回目は渡さない (紙の動きを途中で止めない)', () => {
    const { source, firestore } = setup();
    const received: (readonly OrderSummary[])[] = [];
    source.subscribeOrderSummaries((value) => received.push(value));
    const [active, today] = firestore.queries;
    const moved = [{ id: 'b', data: summaryDoc(1002, '2026-12-02T00:10:00Z', 'processing') }];
    active!.push(moved);
    today!.push(moved);
    expect(received).toHaveLength(1);
    today!.push(moved);
    expect(received).toHaveLength(1);
    // 新しい版が片方のクエリにだけ先に届いたら、新しい版を採る
    const next = [{ id: 'b', data: { ...moved[0]!.data, stage: 'matching', version: 3 } }];
    today!.push(next);
    active!.push(next);
    expect(received.map((value) => value[0]?.stage)).toEqual(['extraction', 'matching']);
  });

  it.each([
    ['進行中のクエリが先に届く', 0],
    ['今日のクエリが先に届く', 1],
  ] as const)(
    '注文の要約は、2 つのクエリの最初のスナップショットがそろうまで渡さない (%s)',
    (_name, firstIndex) => {
      const { source, firestore } = setup();
      const received: (readonly OrderSummary[])[] = [];
      source.subscribeOrderSummaries((value) => received.push(value));
      const first = firestore.queries[firstIndex]!;
      const second = firestore.queries[1 - firstIndex]!;
      first.push([{ id: 'a', data: summaryDoc(1001, '2026-12-02T00:10:00Z', 'needs_review') }]);
      expect(received).toEqual([]);
      second.push([{ id: 'b', data: summaryDoc(1002, '2026-12-02T00:20:00Z', 'processing') }]);
      expect(received).toHaveLength(1);
      expect(received[0]!.map((s) => s.id)).toEqual(['b', 'a']);
    },
  );

  it('本日の数字は stats/today を読み、文書が無いか日付が今日でなければ null', () => {
    const { source, firestore } = setup();
    const received: (Stats | null)[] = [];
    source.subscribeStats((value) => received.push(value));
    const [doc] = firestore.docs;
    expect(doc?.path).toBe('tenants/t1/stats/today');
    const stats = {
      date: '2026-12-02',
      received: 12,
      receivedEmail: 4,
      receivedUpload: 8,
      noEditApprovalRate: 0.8,
      avgSeconds: 95,
    };
    doc?.push(null);
    doc?.push({ ...stats, date: '2026-12-01' });
    doc?.push(stats);
    expect(received).toEqual([null, null, stats]);
  });

  it('活動ログは at の新しい順に 30 件を購読する', () => {
    const { source, firestore } = setup();
    const received: unknown[] = [];
    source.subscribeActivity((value) => received.push(value));
    expect(firestore.queries[0]?.query).toEqual({
      collection: 'tenants/t1/activity',
      orderBy: ['at', 'desc'],
      limit: 30,
    });
    firestore.queries[0]?.push([
      {
        id: 'e1',
        data: {
          at: '2026-12-02T00:10:00Z',
          agentId: 'intake',
          orderId: 'o1',
          message: '受け付けました',
        },
      },
    ]);
    expect(received.at(-1)).toEqual([
      {
        id: 'e1',
        at: '2026-12-02T00:10:00Z',
        agentId: 'intake',
        orderId: 'o1',
        message: '受け付けました',
      },
    ]);
  });
});

describe('本物版の入口: 注文の API', () => {
  it('一覧は1回だけ問い合わせ counts を使う (タブの status・検索・期間・ページを送り、1 ページの件数も応答から読む)', async () => {
    const { source, requests } = setup(() =>
      json({ items: [apiSummary], total: 1, page: 2, page_size: 25, counts }),
    );
    const page = await source.listOrders({
      tab: 'review',
      q: '東山',
      from: '2026-12-01',
      to: '2026-12-02',
      sort: 'newest',
      page: 2,
    });
    expect(requests).toHaveLength(1);
    expect(new URL(requests[0]!.url).pathname).toBe('/orders');
    expect(Object.fromEntries(new URL(requests[0]!.url).searchParams)).toEqual({
      status: 'needs_review,awaiting_approval',
      q: '東山',
      date_from: '2026-12-01',
      date_to: '2026-12-02',
      page: '2',
    });
    expect(page.items[0]).toMatchObject({
      id: 'o1',
      receiptNo: 1042,
      customerName: '東山製作所',
      status: 'needs_review',
      reviewReason: '品番が決まらない',
      lineCount: 3,
    });
    expect(page.total).toBe(1);
    expect(page.page).toBe(2);
    expect(page.pageSize).toBe(25);
    expect(page.counts).toEqual(counts);
  });

  it('「すべて」のタブでは status を送らない', async () => {
    const { source, requests } = setup(() =>
      json({ items: [], total: 0, page: 1, page_size: 20, counts }),
    );
    await source.listOrders({ tab: 'all', q: '', from: '', to: '', sort: 'newest', page: 1 });
    expect(Object.fromEntries(new URL(requests[0]!.url).searchParams)).toEqual({ page: '1' });
  });

  it('版番号は応答から読む (購読中の要約の版番号を使わない)', async () => {
    const { source, firestore } = setup(() =>
      json({ items: [apiSummary], total: 1, page: 1, page_size: 20, counts }),
    );
    source.subscribeOrderSummaries(noop);
    firestore.queries[1]?.push([{ id: 'o1', data: summaryDoc(1042, '2026-12-02T00:30:00Z') }]);
    const page = await source.listOrders({
      tab: 'all',
      q: '',
      from: '',
      to: '',
      sort: 'newest',
      page: 1,
    });
    expect(page.items[0]?.version).toBe(4);
  });

  it('承認は版番号と修正を送る。409 version_conflict なら VersionConflictError', async () => {
    const { source, requests } = setup(() =>
      json({ code: 'version_conflict', current_version: 4 }, 409),
    );
    await expect(
      source.approveOrder('o1', {
        version: 3,
        lineEdits: [{ line_no: 1, product_id: 'p1' }],
        headerEdit: { order_number: 'PO-1' },
      }),
    ).rejects.toBeInstanceOf(VersionConflictError);
    expect(requests[0]?.method).toBe('POST');
    expect(new URL(requests[0]!.url).pathname).toBe('/orders/o1/approve');
    expect(await requests[0]?.json()).toEqual({
      version: 3,
      line_edits: [{ line_no: 1, product_id: 'p1' }],
      header_edit: { order_number: 'PO-1' },
    });
  });

  it('承認で reply_date を送る (null は回答納期を消す)', async () => {
    const { source, requests } = setup(() =>
      json({ outcome: 'resumed', order: { id: 'o1', version: 4 } }),
    );
    await source.approveOrder('o1', {
      version: 3,
      lineEdits: [
        { line_no: 1, reply_date: '2026-12-20' },
        { line_no: 2, reply_date: null },
      ],
      headerEdit: null,
    });
    expect(await requests[0]?.json()).toEqual({
      version: 3,
      line_edits: [
        { line_no: 1, reply_date: '2026-12-20' },
        { line_no: 2, reply_date: null },
      ],
    });
  });

  it('409 invalid_state は VersionConflictError にしない (OrderStateError)', async () => {
    const { source } = setup(() => json({ code: 'invalid_state', current_version: 3 }, 409));
    const error = await source
      .approveOrder('o1', { version: 3, lineEdits: [], headerEdit: null })
      .catch((caught: unknown) => caught);
    expect(error).not.toBeInstanceOf(VersionConflictError);
    expect(error).toBeInstanceOf(OrderStateError);
    await expect(source.retryOrder('o1')).rejects.toBeInstanceOf(OrderStateError);
  });

  it('承認の修正をサーバーが受け付けない (422) ときは InvalidEditError', async () => {
    const { source } = setup(() => json({ detail: [{ msg: 'quantity: null' }] }, 422));
    await expect(
      source.approveOrder('o1', { version: 3, lineEdits: [], headerEdit: null }),
    ).rejects.toBeInstanceOf(InvalidEditError);
  });

  it('差し戻しと再実行の 422 は InvalidEditError にしない (修正を送るのは承認だけ)', async () => {
    const { source } = setup(() => json({ detail: 'reason is empty' }, 422));
    const rejected = await source
      .rejectOrder('o1', { reason: 'x', version: 3 })
      .catch((caught: unknown) => caught);
    expect(rejected).not.toBeInstanceOf(InvalidEditError);
    expect(rejected).toMatchObject({ name: 'ApiError', status: 422 });
    const retried = await source.retryOrder('o1').catch((caught: unknown) => caught);
    expect(retried).not.toBeInstanceOf(InvalidEditError);
    expect(retried).toMatchObject({ name: 'ApiError', status: 422 });
  });

  it('差し戻しは理由と版番号を送る。409 なら VersionConflictError', async () => {
    const { source, requests } = setup(() =>
      json({ code: 'version_conflict', current_version: 4 }, 409),
    );
    await expect(
      source.rejectOrder('o1', { reason: '数量が違う', version: 3 }),
    ).rejects.toBeInstanceOf(VersionConflictError);
    expect(await requests[0]?.json()).toEqual({ reason: '数量が違う', version: 3 });
  });

  it('確認画面の受信日時・確信度・失敗の理由は、注文の詳細から読む', async () => {
    const detail = {
      id: 'b',
      receipt_no: 1002,
      version: 2,
      lines: [],
      received_at: '2026-12-02T00:10:00Z',
      header_confidence: { order_number: 0.97, requested_date: 0.74 },
      failure_reason: '文字を読み取れませんでした',
    };
    const { source, requests } = setup(() => json(detail));
    const review = await source.getOrderReview('b');
    expect(new URL(requests[0]!.url).pathname).toBe('/orders/b');
    expect(review.detail).toEqual(detail);
    expect(review.receivedAt).toBe('2026-12-02T00:10:00Z');
    expect(review.headerConfidence).toEqual({ orderNumber: 0.97, requestedDate: 0.74 });
    expect(review.failureReason).toBe('文字を読み取れませんでした');
  });

  it('明細の入荷予定とほかの注文の仮引当を、注文の詳細の stock から読む (候補は明細の候補のまま)', async () => {
    const candidate = (product_id: string, on_hand: number | null, recommended: boolean) => ({
      product_id,
      code: product_id.toUpperCase(),
      name: '六角ボルト',
      score: 0.9,
      on_hand,
      recommended,
    });
    const line = {
      line_no: 1,
      raw_name: '六角ボルト',
      raw_code: null,
      quantity: 200,
      unit: '本',
      product_id: null,
      product_code: null,
      product_name: null,
      product_locked: false,
      candidates: [candidate('p1', 1200, true), candidate('p2', null, false)],
      confidence: {},
      allocated_quantity: null,
      stock: null,
      reply_date: null,
    };
    const short = {
      ...line,
      line_no: 2,
      product_id: 'p3',
      candidates: [],
      allocated_quantity: 30,
      stock: {
        on_hand: 30,
        as_of: '2026-12-02T15:00:00Z',
        provisional_others: 160,
        incoming: [{ date: '2026-12-14', quantity: 200 }],
      },
    };
    const detail = {
      id: 'b',
      receipt_no: 1002,
      version: 2,
      lines: [line, short],
      received_at: '2026-12-02T00:10:00Z',
      header_confidence: {},
      failure_reason: null,
      reply_draft: '件名: ご注文の受注確認とご回答\n\nご担当者様',
    };
    const { source } = setup(() => json(detail));
    const review = await source.getOrderReview('b');
    expect(review.detail.lines[0]?.candidates.map((c) => [c.on_hand, c.recommended])).toEqual([
      [1200, true],
      [null, false],
    ]);
    expect(review.incoming).toEqual({
      2: { arrivals: [{ date: '2026-12-14', quantity: 200 }], provisional: 160 },
    });
    expect(review.detail.reply_draft).toBe('件名: ご注文の受注確認とご回答\n\nご担当者様');
  });

  it('注文書のアップロードはファイルを multipart で送り、400 なら理由の code で UploadRejectedError', async () => {
    const { source, requests } = setup(() => json({ code: 'too_many_pages' }, 400));
    const file = new File(['%PDF-1.7'], 'order.pdf', { type: 'application/pdf' });
    const error = await source.uploadDocument(file).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(UploadRejectedError);
    expect((error as UploadRejectedError).code).toBe('too_many_pages');
    // jsdom の File を Node の Request に渡すとファイル名が落ちる (テストの環境だけ) ので、
    // multipart の file の欄に PDF として入っていることを確かめる
    expect(requests[0]!.headers.get('Content-Type')).toMatch(/^multipart\/form-data; boundary=/);
    expect(await requests[0]!.text()).toMatch(
      /name="file"; filename=".+"\r\nContent-Type: application\/pdf/,
    );
  });

  it('CSV の出力は、何度でも同じ内容を取り直せる (Blob で返す)', async () => {
    const { source, requests } = setup(
      () => new Response('受付番号\n1042\n', { headers: { 'Content-Type': 'text/csv' } }),
    );
    const blob = await source.downloadExport('e1');
    expect(await blob.text()).toBe('受付番号\n1042\n');
    expect(new URL(requests[0]!.url).pathname).toBe('/exports/e1.csv');
  });

  it('CSV の出力は、出すものが無ければ (409 nothing_to_export) NothingToExportError', async () => {
    const { source } = setup(() => json({ code: 'nothing_to_export', current_version: null }, 409));
    await expect(source.createExport()).rejects.toBeInstanceOf(NothingToExportError);
  });

  it('CSV の出力の状況は、まだ出していない件数と過去の出力を API から読む', async () => {
    const exports = [
      {
        id: 'e1',
        created_at: '2026-12-02T00:00:00Z',
        order_count: 3,
        encoding: 'shift_jis',
        reflected_in_import_id: null,
      },
    ];
    const { source } = setup(() => json({ pending_count: 2, items: exports }));
    expect(await source.getExportStatus()).toEqual({ pending: 2, exports });
  });
});

describe('本物版の入口: 品番マスタ・在庫と利用者の API', () => {
  it('品番マスタ・在庫の一覧は、品番マスタと在庫を合わせ、品番・品名で探す', async () => {
    const products = [
      {
        id: 'p1',
        code: 'HB-M8-30',
        name: '六角ボルト',
        unit: '本',
        unit_price: 18,
        kind: 'stock',
        lead_time_days: null,
      },
      {
        id: 'p2',
        code: 'HN-M8',
        name: '六角ナット',
        unit: '個',
        unit_price: 6,
        kind: 'stock',
        lead_time_days: null,
      },
    ];
    const inventory = [
      {
        product_id: 'p2',
        on_hand: 800,
        // 在庫数の時点は日時。東京の日付にする (15:30Z は東京の翌日)
        as_of: '2026-12-02T15:30:00Z',
        provisional: 160,
        incoming: [{ date: '2026-12-10', quantity: 500 }],
      },
    ];
    const { source } = setup((request) =>
      json(new URL(request.url).pathname === '/products' ? products : inventory),
    );
    expect(await source.listInventory('ナット')).toEqual([
      {
        product: products[1],
        onHand: 800,
        asOf: '2026-12-03',
        provisional: 160,
        incoming: [{ date: '2026-12-10', quantity: 500 }],
      },
    ]);
    // 在庫の行が無い品目は、在庫数・仮引当を持たない
    expect(await source.listInventory('ボルト')).toEqual([
      { product: products[0], onHand: null, asOf: null, provisional: null, incoming: [] },
    ]);
  });

  it('品番マスタ・取引先の登録は、ID を付けずに PUT で送る', async () => {
    const { source, requests } = setup(() => json([]));
    const product = {
      code: 'P-1001',
      name: '六角ボルト M8x30',
      unit: '本',
      unit_price: 12,
      kind: 'stock' as const,
      lead_time_days: null,
    };
    await source.putProducts([product]);
    await source.putCustomers([{ code: 'C006', name: '新町商事', email: null, fax: null }]);
    expect(requests.map((r) => [r.method, new URL(r.url).pathname])).toEqual([
      ['PUT', '/products'],
      ['PUT', '/customers'],
    ]);
    expect(await requests[0]!.json()).toEqual([product]);
    expect(await requests[1]!.json()).toEqual([
      { code: 'C006', name: '新町商事', email: null, fax: null },
    ]);
  });

  it('在庫数を直すと PUT /inventory で品目と在庫数を送る', async () => {
    const { source, requests } = setup(() => json([]));
    await source.putInventory([{ product_id: 'p1', on_hand: 30 }]);
    expect(requests[0]?.method).toBe('PUT');
    expect(new URL(requests[0]!.url).pathname).toBe('/inventory');
    expect(await requests[0]!.json()).toEqual([{ product_id: 'p1', on_hand: 30 }]);
  });

  it('PUT /products の 422 は、行の位置 (0 始まり)・項目・種類を持つ InvalidRowsError になる', async () => {
    const detail = [
      { loc: ['body', 1, 'code'], msg: 'code が 1 件目と重なっています', type: 'value_error' },
      { loc: ['body', 0, 'kind'], msg: "Input should be 'stock'", type: 'literal_error' },
      { loc: ['body'], msg: 'Input should be a valid list', type: 'list_type' },
    ];
    const { source } = setup(() => json({ detail }, 422));
    const error = await source.putProducts([]).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(InvalidRowsError);
    expect((error as InvalidRowsError).rows).toEqual([
      { index: 1, field: 'code', type: 'value_error' },
      { index: 0, field: 'kind', type: 'literal_error' },
      { index: null, field: null, type: 'list_type' },
    ]);
  });

  it('422 の detail が配列でなければ、行の無い InvalidRowsError になる', async () => {
    const { source } = setup(() => json({ detail: 'invalid' }, 422));
    const error = await source.putProducts([]).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(InvalidRowsError);
    expect((error as InvalidRowsError).rows).toEqual([]);
  });

  it('PUT /customers・/inventory の 422 も InvalidRowsError になる', async () => {
    const detail = [{ loc: ['body', 0, 'on_hand'], msg: 'x', type: 'value_error' }];
    const { source } = setup(() => json({ detail }, 422));
    await expect(source.putCustomers([])).rejects.toBeInstanceOf(InvalidRowsError);
    await expect(source.putInventory([])).rejects.toBeInstanceOf(InvalidRowsError);
  });

  it('最後の管理者の停止は 409 last_admin で断られ、LastAdminError になる', async () => {
    const { source } = setup(() =>
      json({ code: 'last_admin', message: 'the last admin cannot be deactivated' }, 409),
    );
    await expect(source.deactivateUser('u9')).rejects.toBeInstanceOf(LastAdminError);
  });

  it.each([
    [409, 'conflict'],
    [502, 'upstream_failure'],
  ] as const)('招待が %i %s で断られたら、その code を持つ InviteError', async (status, code) => {
    const { source } = setup(() => json({ code, message: 'x' }, status));
    const error = await source
      .inviteUser({ email: 'sato@example.com', display_name: '佐藤', role: 'viewer' })
      .catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(InviteError);
    expect((error as InviteError).code).toBe(code);
  });

  it('利用者の一覧は GET /users から読む', async () => {
    const users = [
      {
        uid: 'u1',
        display_name: '佐藤 花子',
        email: 'sato@example.com',
        role: 'approver',
        active: true,
      },
    ];
    const { source, requests } = setup(() => json(users));
    expect(await source.listUsers()).toEqual(users);
    expect(new URL(requests[0]!.url).pathname).toBe('/users');
  });

  describe('在庫の取り込み', () => {
    const draft = {
      id: 'i1',
      as_of: null,
      status: 'draft',
      file_name: 'stock.csv',
      version: 1,
      created_at: '2026-12-02T01:00:00Z',
      applied_at: null,
      reflected_export_ids: [],
      rows: [],
      unknown_codes: [],
      unreadable_rows: [],
    };
    const file = new File(['品番,在庫数\nHB-M8-30,10'], 'stock.csv', { type: 'text/csv' });
    const request = {
      version: 1,
      as_of: '2026-12-02T10:30:00+09:00',
      reflected_export_ids: ['e1'],
      rows: [
        { product_id: 'p1', product_code: 'HB-M8-30', current: 12, new: 10, unchanged: false },
      ],
    };

    it('ファイルを POST /inventory/imports に multipart で送り、下書きを返す', async () => {
      const { source, requests } = setup(() => json(draft, 201));
      expect(await source.createInventoryImport(file)).toEqual(draft);
      const sent = requests[0]!;
      expect(sent.method).toBe('POST');
      expect(new URL(sent.url).pathname).toBe('/inventory/imports');
      // jsdom の File を Node の Request に渡すとファイル名が落ちる (テストの環境だけ) ので、
      // multipart の file の欄に CSV として入っていることを確かめる
      expect(sent.headers.get('Content-Type')).toMatch(/^multipart\/form-data; boundary=/);
      expect(await sent.text()).toMatch(/name="file"; filename=".+"\r\nContent-Type: text\/csv/);
    });

    it.each(['unsupported_type', 'too_large', 'too_many_rows', 'no_header', 'empty'])(
      'ファイルを断る 400 (%s) は ImportRejectedError になる',
      async (code) => {
        const { source } = setup(() => json({ code }, 400));
        await expect(source.createInventoryImport(file)).rejects.toMatchObject({
          name: 'ImportRejectedError',
          code,
        });
      },
    );

    it('知らない理由の 400 は ImportRejectedError にせず ApiError のまま', async () => {
      const { source } = setup(() => json({ code: 'something_new' }, 400));
      await expect(source.createInventoryImport(file)).rejects.toMatchObject({
        name: 'ApiError',
        status: 400,
      });
    });

    it('反映は POST /inventory/imports/{id}/apply に版・時点 (オフセット付き)・行・出力を送る', async () => {
      const { source, requests } = setup(() => json({ ...draft, status: 'applied' }));
      expect((await source.applyInventoryImport('i1', request)).status).toBe('applied');
      const sent = requests[0]!;
      expect(sent.method).toBe('POST');
      expect(new URL(sent.url).pathname).toBe('/inventory/imports/i1/apply');
      expect(await sent.json()).toEqual(request);
    });

    it.each(['version_conflict', 'invalid_state'] as const)(
      '反映の 409 (%s) は ImportConflictError になる',
      async (code) => {
        const { source } = setup(() => json({ code }, 409));
        await expect(source.applyInventoryImport('i1', request)).rejects.toMatchObject({
          name: 'ImportConflictError',
          code,
        });
      },
    );

    it('反映の行の誤り (422) は InvalidRowsError になる (行の位置と項目の名前を取る)', async () => {
      const detail = [{ loc: ['body', 'rows', 0, 'new'], msg: 'x', type: 'greater_than_equal' }];
      const { source } = setup(() => json({ detail }, 422));
      await expect(source.applyInventoryImport('i1', request)).rejects.toMatchObject({
        name: 'InvalidRowsError',
        rows: [{ index: 0, field: 'new', type: 'greater_than_equal' }],
      });
    });

    it('取り消しは POST /inventory/imports/{id}/discard に版を送る', async () => {
      const { source, requests } = setup(() => json({ ...draft, status: 'discarded' }));
      expect((await source.discardInventoryImport('i1', 3)).status).toBe('discarded');
      const sent = requests[0]!;
      expect(new URL(sent.url).pathname).toBe('/inventory/imports/i1/discard');
      expect(await sent.json()).toEqual({ version: 3 });
    });

    it('取り消しの 409 も ImportConflictError になる', async () => {
      const { source } = setup(() => json({ code: 'invalid_state' }, 409));
      await expect(source.discardInventoryImport('i1', 3)).rejects.toBeInstanceOf(
        ImportConflictError,
      );
    });
  });

  it('ほかの失敗は、状態コードを持つ ApiError になる', async () => {
    const { source } = setup(() => json({ detail: 'not implemented' }, 501));
    await expect(source.listProducts()).rejects.toMatchObject({ name: 'ApiError', status: 501 });
    // 品番マスタ・取引先の登録と在庫の一覧は、もう「まだ無い機能」ではない
    await expect(source.putProducts([])).rejects.toMatchObject({ name: 'ApiError', status: 501 });
    await expect(source.putCustomers([])).rejects.toMatchObject({ name: 'ApiError', status: 501 });
    await expect(source.listInventory('')).rejects.toMatchObject({ name: 'ApiError', status: 501 });
  });
});
