import { createApiClient } from '../live/api-client';
import type { DocSnapshot, FirestoreQuery, FirestoreReader } from '../live/firestore-reader';
import type { Session } from '../live/session';
import {
  LastAdminError,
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
};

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
    // 新しい版が片方のクエリにだけ先に届いたら、新しい版を採る
    const next = [{ id: 'b', data: { ...moved[0]!.data, stage: 'matching', version: 3 } }];
    today!.push(next);
    active!.push(next);
    expect(received.map((value) => value[0]?.stage)).toEqual(['extraction', 'matching']);
  });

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
  it('注文一覧は、タブの status・検索・期間・ページを送り、要約を画面の形にし、タブごとの件数を数える', async () => {
    const { source, requests } = setup((request) => {
      const status = new URL(request.url).searchParams.get('status');
      const total = { 'needs_review,awaiting_approval': 1 }[status ?? ''] ?? 7;
      return json({
        items: status === 'needs_review,awaiting_approval' ? [apiSummary] : [],
        page: 1,
        total,
      });
    });
    const page = await source.listOrders({
      tab: 'review',
      q: '東山',
      from: '2026-12-01',
      to: '2026-12-02',
      sort: 'newest',
      page: 1,
    });
    const reviewRequest = requests.find(
      (r) => new URL(r.url).searchParams.get('status') === 'needs_review,awaiting_approval',
    )!;
    expect(Object.fromEntries(new URL(reviewRequest.url).searchParams)).toEqual({
      status: 'needs_review,awaiting_approval',
      q: '東山',
      date_from: '2026-12-01',
      date_to: '2026-12-02',
      page: '1',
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
    expect(page.counts).toEqual({
      all: 7,
      processing: 7,
      review: 1,
      confirmed: 7,
      rejected: 7,
      failed: 7,
    });
  });

  it('承認は版番号と修正を送る。409 なら VersionConflictError', async () => {
    const { source, requests } = setup(() => json({ detail: 'version_conflict' }, 409));
    await expect(
      source.approveOrder('o1', {
        version: 3,
        lineEdits: [{ line_no: 1, product_id: 'p1' }],
        headerEdit: { order_number: 'PO-1' },
        replyDates: [],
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

  it('差し戻しは理由と版番号を送る。409 なら VersionConflictError', async () => {
    const { source, requests } = setup(() => json({ detail: 'version_conflict' }, 409));
    await expect(
      source.rejectOrder('o1', { reason: '数量が違う', version: 3 }),
    ).rejects.toBeInstanceOf(VersionConflictError);
    expect(await requests[0]?.json()).toEqual({ reason: '数量が違う', version: 3 });
  });

  it('確認画面の受信日時は、購読中の注文の要約から引く', async () => {
    const detail = { id: 'b', receipt_no: 1002, version: 2, lines: [] };
    const { source, firestore } = setup(() => json(detail));
    source.subscribeOrderSummaries(noop);
    firestore.queries[1]?.push([{ id: 'b', data: summaryDoc(1002, '2026-12-02T00:10:00Z') }]);
    const review = await source.getOrderReview('b');
    expect(review.detail).toEqual(detail);
    expect(review.receivedAt).toBe('2026-12-02T00:10:00Z');
    expect(review.candidateExtras).toEqual({});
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
    const inventory = [{ product_id: 'p2', on_hand: 800, as_of: '2026-12-01' }];
    const { source } = setup((request) =>
      json(new URL(request.url).pathname === '/products' ? products : inventory),
    );
    expect(await source.listInventory('ナット')).toEqual([
      { product: products[1], onHand: 800, asOf: '2026-12-01', provisional: null, incoming: [] },
    ]);
  });

  it('最後の管理者の停止は 409 last_admin で断られ、LastAdminError になる', async () => {
    const { source } = setup(() => json({ detail: 'last_admin' }, 409));
    await expect(source.deactivateUser('u9')).rejects.toBeInstanceOf(LastAdminError);
  });

  it('ほかの失敗は、状態コードを持つ ApiError になる', async () => {
    const { source } = setup(() => json({ detail: 'not implemented' }, 501));
    await expect(source.listProducts()).rejects.toMatchObject({ name: 'ApiError', status: 501 });
  });
});
