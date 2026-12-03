import { orderSummary } from '../../../test/order-summary';
import { VersionConflictError } from './data-source';
import { createFixtureDataSource } from './fixture-data-source';

const stopped = orderSummary({
  id: 'o1042',
  receiptNo: 1042,
  customerName: '東山製作所',
  stage: 'matching',
  status: 'needs_review',
  lineCount: 3,
  version: 3,
});
const awaiting = orderSummary({
  id: 'o1039',
  receiptNo: 1039,
  customerName: '北浜工業',
  stage: 'done',
  status: 'awaiting_approval',
  lineCount: 2,
  version: 5,
});
const failed = orderSummary({ id: 'o1029', stage: 'extraction', status: 'failed', version: 2 });
const shortage = orderSummary({
  id: 'o1040',
  receiptNo: 1040,
  stage: 'allocation',
  status: 'needs_review',
  lineCount: 3,
  version: 2,
});

function source() {
  return createFixtureDataSource({ orderSummaries: [stopped, awaiting, failed] });
}

const noEdits = { lineEdits: [], headerEdit: null };

describe('架空データ版の入口: 確認画面の内容', () => {
  it('照合で止まった注文は、1 行目の品番が決まらず、候補 2 件に在庫数と推奨が付く', async () => {
    const review = await source().getOrderReview('o1042');
    const line = review.detail.lines[0]!;
    expect(line.product_id).toBeNull();
    expect(line.candidates.map((c) => c.code)).toEqual(['HB-M8-30', 'HB-M8-30F']);
    expect(line.candidates.map((c) => [c.on_hand, c.recommended])).toEqual([
      [1200, true],
      [300, false],
    ]);
    // 照合で止まった注文は、在庫係がまだ (結果なし)
    expect(review.detail.lines.map((l) => l.allocation_outcome)).toEqual([null, null, null]);
    expect(review.detail.review_reasons[0]).toMatch(/^1行目の品番欄が空いていたので/);
  });

  it('在庫で止まった注文は、1 行目の在庫係の結果が short で、引当が無く、入荷予定と仮引当を持つ', async () => {
    const review = await createFixtureDataSource({ orderSummaries: [shortage] }).getOrderReview(
      'o1040',
    );
    const [first, ...rest] = review.detail.lines;
    expect(first).toMatchObject({ allocation_outcome: 'short', allocated_quantity: null });
    expect(rest.map((l) => l.allocation_outcome)).toEqual(rest.map(() => 'allocated'));
    expect(review.incoming[1]?.provisional).toBe(120);
    expect(review.incoming[1]?.arrivals).toHaveLength(2);
  });

  it('失敗した注文には、失敗の理由を添える', async () => {
    expect((await source().getOrderReview('o1029')).failureReason).toMatch(/読み取れませんでした/);
  });

  it('知らない注文は throw する', async () => {
    await expect(source().getOrderReview('nope')).rejects.toThrow();
  });
});

describe('架空データ版の入口: 承認', () => {
  it('needs_review を直さずに承認すると、次の段階から再開する (resumed)', async () => {
    const s = source();
    const result = await s.approveOrder('o1042', { version: 3, ...noEdits });
    expect(result.outcome).toBe('resumed');
    expect(s.getOrderSummaries()[0]).toMatchObject({
      stage: 'allocation',
      status: 'processing',
      version: 4,
    });
  });

  it('候補を選んで承認すると、その品番で確定して再開する', async () => {
    const s = source();
    const result = await s.approveOrder('o1042', {
      version: 3,
      ...noEdits,
      lineEdits: [{ line_no: 1, product_id: 'product-HB-M8-30' }],
    });
    expect(result.order.lines[0]).toMatchObject({
      product_id: 'product-HB-M8-30',
      product_code: 'HB-M8-30',
    });
    expect((await s.getOrderReview('o1042')).detail.lines[0]?.product_code).toBe('HB-M8-30');
  });

  it('回答納期は明細の修正の reply_date で入れ、null で消す (最終承認待ちなら回答係から作り直す)', async () => {
    const s = source();
    const result = await s.approveOrder('o1039', {
      version: 5,
      ...noEdits,
      lineEdits: [{ line_no: 1, reply_date: '2026-12-20' }],
    });
    expect(result.outcome).toBe('recomputing');
    expect(s.getOrderSummaries()[1]).toMatchObject({ stage: 'reply', status: 'processing' });
    expect(result.order.lines[0]?.reply_date).toBe('2026-12-20');
    expect(result.order.lines[1]?.reply_date).not.toBeNull();
    const cleared = createFixtureDataSource({ orderSummaries: [awaiting] });
    const next = await cleared.approveOrder('o1039', {
      version: 5,
      ...noEdits,
      lineEdits: [{ line_no: 2, reply_date: null }],
    });
    expect(next.order.lines[1]?.reply_date).toBeNull();
  });

  it('awaiting_approval を直さずに承認すると確定 (confirmed)', async () => {
    const s = source();
    expect((await s.approveOrder('o1039', { version: 5, ...noEdits })).outcome).toBe('confirmed');
    expect(s.getOrderSummaries()[1]?.status).toBe('confirmed');
  });

  it('計算に関わる項目を直すと、やり直す (recomputing)。取引先なら照合係から', async () => {
    const s = source();
    const quantity = await s.approveOrder('o1039', {
      version: 5,
      ...noEdits,
      lineEdits: [{ line_no: 1, quantity: 999 }],
    });
    expect(quantity.outcome).toBe('recomputing');
    expect(s.getOrderSummaries()[1]).toMatchObject({ stage: 'allocation', status: 'processing' });
    await s.approveOrder('o1042', {
      version: 3,
      ...noEdits,
      headerEdit: { customer_id: 'customer-西川商店' },
    });
    expect(s.getOrderSummaries()[0]).toMatchObject({ stage: 'matching', status: 'processing' });
  });

  it('最終承認待ちで注文番号を直すと、回答係から作り直す (recomputing)', async () => {
    const s = source();
    const result = await s.approveOrder('o1039', {
      version: 5,
      ...noEdits,
      headerEdit: { order_number: 'PO-9' },
    });
    expect(result.outcome).toBe('recomputing');
    expect(s.getOrderSummaries()[1]).toMatchObject({ stage: 'reply', status: 'processing' });
  });

  it('版番号が違えば VersionConflictError', async () => {
    await expect(source().approveOrder('o1042', { version: 2, ...noEdits })).rejects.toBeInstanceOf(
      VersionConflictError,
    );
  });
});

describe('架空データ版の入口: 差し戻しと再実行', () => {
  it('差し戻すと rejected になり、版番号が違えば VersionConflictError', async () => {
    const s = source();
    await expect(s.rejectOrder('o1042', { reason: 'x', version: 1 })).rejects.toBeInstanceOf(
      VersionConflictError,
    );
    const detail = await s.rejectOrder('o1042', { reason: '取引先に確認する', version: 3 });
    expect(detail.status).toBe('rejected');
  });

  it('再実行すると、失敗した段階が作業中になる', async () => {
    const s = source();
    const detail = await s.retryOrder('o1029');
    expect(detail).toMatchObject({ status: 'processing', stage: 'extraction' });
  });
});
