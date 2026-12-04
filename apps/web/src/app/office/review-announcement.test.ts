import { orderSummary } from '../../test/order-summary';
import { reviewAnnouncement } from './review-announcement';

const review = (id: string, receiptNo: number, stage: 'matching' | 'extraction' = 'matching') =>
  orderSummary({ id, receiptNo, stage, status: 'needs_review' });
const approval = (id: string, receiptNo: number) =>
  orderSummary({ id, receiptNo, stage: 'done', status: 'awaiting_approval' });

describe('reviewAnnouncement', () => {
  it('names the crew member and the receipt number when one order joins the queue', () => {
    expect(reviewAnnouncement([review('a', 1)], [review('a', 1), review('b', 1042)])).toBe(
      '照合係が #1042 の確認をお願いしました',
    );
    expect(reviewAnnouncement([], [review('b', 1043, 'extraction')])).toBe(
      '読取係が #1043 の確認をお願いしました',
    );
  });

  it('says final approval is waiting when the new order awaits the manager', () => {
    expect(reviewAnnouncement([], [approval('c', 1039)])).toBe('#1039 が最終承認待ちになりました');
  });

  it('gives only the count when several orders join at once', () => {
    expect(
      reviewAnnouncement([review('a', 1)], [review('a', 1), review('b', 2), approval('c', 3)]),
    ).toBe('確認待ちが 2 件増えました');
  });

  it('gives only the count when the count rises but the change is not a single new order', () => {
    expect(
      reviewAnnouncement(
        [review('a', 1), review('b', 2)],
        [review('c', 3), review('d', 4), review('e', 5)],
      ),
    ).toBe('確認待ちが 1 件増えました');
  });

  it('returns null when the count falls or stays the same', () => {
    expect(reviewAnnouncement([review('a', 1), review('b', 2)], [review('a', 1)])).toBeNull();
    expect(reviewAnnouncement([review('a', 1)], [review('b', 2)])).toBeNull();
    expect(reviewAnnouncement([review('a', 1)], [review('a', 1)])).toBeNull();
  });
});
