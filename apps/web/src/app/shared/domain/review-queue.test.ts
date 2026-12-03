import { orderSummary } from '../../../test/order-summary';
import { reviewQueue } from './review-queue';

const now = Temporal.Instant.from('2026-12-02T01:00:00Z');

describe('reviewQueue', () => {
  it('確認待ちは needs_review と awaiting_approval で、待ち時間の長い順に並べる', () => {
    const queue = reviewQueue(
      [
        orderSummary({ id: 'a', status: 'needs_review', updatedAt: '2026-12-02T00:50:00Z' }),
        orderSummary({ id: 'b', status: 'processing', updatedAt: '2026-12-02T00:00:00Z' }),
        orderSummary({
          id: 'c',
          stage: 'done',
          status: 'awaiting_approval',
          updatedAt: '2026-12-02T00:48:00Z',
        }),
        orderSummary({ id: 'd', stage: 'done', status: 'confirmed' }),
      ],
      now,
    );
    expect(queue.orders.map((o) => o.id)).toEqual(['c', 'a']);
    expect(queue.count).toBe(2);
  });

  it('最長の待ち時間は、いちばん古い updatedAt からの秒数', () => {
    const queue = reviewQueue(
      [orderSummary({ id: 'a', status: 'needs_review', updatedAt: '2026-12-02T00:48:00Z' })],
      now,
    );
    expect(queue.longestWaitSeconds).toBe(12 * 60);
  });

  it('確認待ちがなければ 0 件で、最長の待ち時間は null', () => {
    expect(reviewQueue([], now)).toEqual({ orders: [], count: 0, longestWaitSeconds: null });
  });
});
