import { orderSummary } from '../../../test/order-summary';
import { NothingToExportError, type OrderListQuery } from './data-source';
import { createFixtureDataSource } from './fixture-data-source';
import { fixtureDetail, orderPageSize, queryOrders } from './fixture-orders';

const base: OrderListQuery = { tab: 'all', q: '', from: '', to: '', sort: 'newest', page: 1 };

const summaries = [
  orderSummary({
    id: 'a',
    receiptNo: 1041,
    customerName: '東山製作所',
    status: 'confirmed',
    stage: 'done',
    receivedAt: '2026-11-30T01:00:00Z',
  }),
  orderSummary({
    id: 'b',
    receiptNo: 1042,
    customerName: '西川商店',
    status: 'needs_review',
    stage: 'matching',
    receivedAt: '2026-12-01T01:00:00Z',
  }),
  orderSummary({
    id: 'c',
    receiptNo: 1043,
    customerName: '北浜工業',
    status: 'processing',
    stage: 'extraction',
    receivedAt: '2026-12-02T01:00:00Z',
  }),
];

describe('queryOrders (架空データ版の注文一覧)', () => {
  it('新しい順に並べ、タブごとの件数を付ける', () => {
    const page = queryOrders(summaries, base);
    expect(page.items.map((s) => s.id)).toEqual(['c', 'b', 'a']);
    expect(page.counts).toMatchObject({ all: 3, processing: 1, review: 1, confirmed: 1 });
    expect(page.total).toBe(3);
  });

  it('古い順にも並べられる', () => {
    expect(queryOrders(summaries, { ...base, sort: 'oldest' }).items.map((s) => s.id)).toEqual([
      'a',
      'b',
      'c',
    ]);
  });

  it('タブで絞り込む (件数は絞り込む前のタブごと)', () => {
    const page = queryOrders(summaries, { ...base, tab: 'review' });
    expect(page.items.map((s) => s.id)).toEqual(['b']);
    expect(page.total).toBe(1);
    expect(page.counts.all).toBe(3);
  });

  it.each([
    ['1042', ['b']],
    ['#1043', ['c']],
    ['東山', ['a']],
  ])('「%s」で注文番号・取引先を検索する', (q, ids) => {
    expect(queryOrders(summaries, { ...base, q }).items.map((s) => s.id)).toEqual(ids);
  });

  it('品名でも検索する (明細の品名)', () => {
    const name = fixtureDetail(summaries[1]!).lines[0]!.raw_name;
    expect(queryOrders(summaries, { ...base, q: name }).items.map((s) => s.id)).toContain('b');
  });

  it('期間 (受信日の東京の日付、両端を含む) で絞り込む', () => {
    const page = queryOrders(summaries, { ...base, from: '2026-12-01', to: '2026-12-01' });
    expect(page.items.map((s) => s.id)).toEqual(['b']);
    expect(page.counts.all).toBe(1);
  });

  it(`1 ページ ${orderPageSize} 件でページを送る`, () => {
    const many = Array.from({ length: orderPageSize + 5 }, (_, i) =>
      orderSummary({
        id: `o${i}`,
        receiptNo: 2000 + i,
        receivedAt: `2026-12-01T00:${String(i).padStart(2, '0')}:00Z`,
      }),
    );
    expect(queryOrders(many, base).items).toHaveLength(orderPageSize);
    expect(queryOrders(many, { ...base, page: 2 }).items).toHaveLength(5);
    expect(queryOrders(many, { ...base, page: 2 }).total).toBe(orderPageSize + 5);
  });
});

describe('架空データ版の入口: まとめて承認', () => {
  const awaiting = (id: string, batchApprovable: boolean) =>
    orderSummary({ id, stage: 'done', status: 'awaiting_approval', batchApprovable, version: 3 });

  it('問題なしの注文を確定にし、版番号を上げる', async () => {
    const source = createFixtureDataSource({ orderSummaries: [awaiting('a', true)] });
    const result = await source.approveBatch([{ orderId: 'a', version: 3 }]);
    expect(result).toEqual({ confirmed: ['a'], skipped: [] });
    expect(source.getOrderSummaries()[0]).toMatchObject({ status: 'confirmed', version: 4 });
  });

  it('版番号が違う注文と、問題なしでない注文は飛ばす', async () => {
    const source = createFixtureDataSource({
      orderSummaries: [awaiting('a', true), awaiting('b', false)],
    });
    const result = await source.approveBatch([
      { orderId: 'a', version: 2 },
      { orderId: 'b', version: 3 },
    ]);
    expect(result.confirmed).toEqual([]);
    expect(result.skipped.map((s) => s.order_id)).toEqual(['a', 'b']);
  });
});

describe('架空データ版の入口: CSV 出力', () => {
  it('まだ出力していない確定の件数を数え、出力すると過去の出力に 1 件増える', async () => {
    const source = createFixtureDataSource({
      orderSummaries: [
        orderSummary({ id: 'a', stage: 'done', status: 'confirmed' }),
        orderSummary({ id: 'b', stage: 'done', status: 'confirmed' }),
      ],
    });
    expect(await source.getExportStatus()).toEqual({ pending: 2, exports: [] });
    const created = await source.createExport();
    expect(created.order_count).toBe(2);
    const status = await source.getExportStatus();
    expect(status.pending).toBe(0);
    expect(status.exports.map((e) => e.id)).toEqual([created.id]);
  });

  it('まだ出力していない確定の注文が無ければ、出力せずに NothingToExportError', async () => {
    const source = createFixtureDataSource({
      orderSummaries: [orderSummary({ id: 'a', stage: 'done', status: 'confirmed' })],
    });
    await source.createExport();
    await expect(source.createExport()).rejects.toBeInstanceOf(NothingToExportError);
    expect((await source.getExportStatus()).exports).toHaveLength(1);
  });

  it('過去の出力は何度でも同じ CSV をダウンロードできる', async () => {
    const source = createFixtureDataSource({
      orderSummaries: [
        orderSummary({ id: 'a', receiptNo: 1041, stage: 'done', status: 'confirmed' }),
      ],
    });
    const created = await source.createExport();
    const first = await (await source.downloadExport(created.id)).text();
    const second = await (await source.downloadExport(created.id)).text();
    expect(first).toContain('1041');
    expect(second).toBe(first);
  });
});

describe('架空データ版の入口: アップロード', () => {
  const file = (name: string, size = 100) =>
    new File([new Uint8Array(size)], name, { type: 'application/pdf' });

  it('新しい注文書は受付係の注文になる', async () => {
    const source = createFixtureDataSource();
    const response = await source.uploadDocument(file('order.pdf'));
    expect(response.duplicate).toBe(false);
    expect(source.getOrderSummaries()).toEqual([
      expect.objectContaining({ id: response.order_id, stage: 'intake', status: 'processing' }),
    ]);
  });

  it('同じ注文書をもう一度送ると duplicate: true と、既存の注文を返す', async () => {
    const source = createFixtureDataSource();
    const first = await source.uploadDocument(file('order.pdf'));
    const second = await source.uploadDocument(file('order.pdf'));
    expect(second).toMatchObject({ duplicate: true, order_id: first.order_id });
    expect(source.getOrderSummaries()).toHaveLength(1);
  });

  it('サーバーが断る場合 (30 ページ超など) を、ファイル名で模擬する', async () => {
    const source = createFixtureDataSource();
    await expect(source.uploadDocument(file('too-many-pages.pdf'))).rejects.toMatchObject({
      code: 'too_many_pages',
    });
  });
});
