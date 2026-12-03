import { orderSummary } from '../../../test/order-summary';
import { simulateTick } from './fixture-simulation';

const now = Temporal.Instant.from('2026-12-02T01:00:00Z');

function byId(summaries: ReturnType<typeof simulateTick>['summaries'], id: string) {
  const found = summaries.find((s) => s.id === id);
  if (!found) throw new Error(`${id} が無い`);
  return found;
}

describe('simulateTick (架空データ版の更新の模擬 1 回分)', () => {
  it('作業中の注文を次の段階へ進め、updatedAt と version を新しくする', () => {
    const { summaries } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1041, stage: 'intake', status: 'processing' })],
      1,
      now,
    );
    expect(byId(summaries, 'o1')).toMatchObject({
      stage: 'extraction',
      status: 'processing',
      updatedAt: now.toString(),
      version: 2,
    });
  });

  it('回答を終えた注文は awaiting_approval (stage は done) になる', () => {
    const { summaries } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1041, stage: 'reply', status: 'processing' })],
      1,
      now,
    );
    expect(byId(summaries, 'o1')).toMatchObject({ stage: 'done', status: 'awaiting_approval' });
  });

  it('順番待ちの注文は、同じ段階で作業中になる', () => {
    const { summaries } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1040, stage: 'extraction', status: 'queued' })],
      1,
      now,
    );
    expect(byId(summaries, 'o1')).toMatchObject({ stage: 'extraction', status: 'processing' });
  });

  it('確認待ちの注文は、人が確認するまで動かない', () => {
    const before = orderSummary({
      id: 'o1',
      receiptNo: 1041,
      stage: 'matching',
      status: 'needs_review',
    });
    const { summaries } = simulateTick([before], 1, now);
    expect(byId(summaries, 'o1')).toEqual(before);
  });

  it('5 回に 1 回、読取の注文が照合を飛ばして在庫へ進む (段階を飛ぶ更新)', () => {
    const { summaries } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1042, stage: 'extraction', status: 'processing' })],
      4,
      now,
    );
    expect(byId(summaries, 'o1').stage).toBe('allocation');
  });

  it('最終承認待ちが 3 件を超えたら、いちばん古いものを確定にする', () => {
    const awaiting = [1, 2, 3, 4].map((n) =>
      orderSummary({
        id: `a${n}`,
        receiptNo: 1000 + n,
        stage: 'done',
        status: 'awaiting_approval',
        updatedAt: `2026-12-02T00:0${n}:00Z`,
      }),
    );
    const { summaries } = simulateTick(awaiting, 1, now);
    expect(byId(summaries, 'a1').status).toBe('confirmed');
    expect(summaries.filter((s) => s.status === 'awaiting_approval')).toHaveLength(3);
  });

  it('3 回に 1 回、新しい注文書が受付係に届く', () => {
    const { summaries } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1045, stage: 'done', status: 'confirmed' })],
      3,
      now,
    );
    expect(summaries.find((s) => s.receiptNo === 1046)).toMatchObject({
      stage: 'intake',
      status: 'processing',
    });
  });

  it('変わった注文ごとに、活動ログを新しい順で返す', () => {
    const { activity } = simulateTick(
      [orderSummary({ id: 'o1', receiptNo: 1041, stage: 'intake', status: 'processing' })],
      1,
      now,
    );
    expect(activity).toEqual([
      expect.objectContaining({ orderId: 'o1', agentId: 'intake', at: now.toString() }),
    ]);
  });

  it('同じ入力なら、必ず同じ結果になる', () => {
    const input = [
      orderSummary({ id: 'o1', receiptNo: 1041, stage: 'intake', status: 'processing' }),
      orderSummary({ id: 'o2', receiptNo: 1042, stage: 'extraction', status: 'processing' }),
    ];
    expect(simulateTick(input, 7, now)).toEqual(simulateTick(input, 7, now));
  });
});
