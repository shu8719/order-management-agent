import { orderSummary } from '../../../test/order-summary';
import { countByTab, isInTab, orderTabs } from './order-tabs';

describe('注文一覧の絞り込みのタブ (docs/prd.md 「注文一覧」の対応表)', () => {
  it('タブは すべて・処理中・確認待ち・確定・差し戻し・失敗 の順', () => {
    expect(orderTabs).toEqual(['all', 'processing', 'review', 'confirmed', 'rejected', 'failed']);
  });

  it.each([
    [
      'all',
      [
        'queued',
        'processing',
        'needs_review',
        'awaiting_approval',
        'confirmed',
        'rejected',
        'failed',
      ],
    ],
    ['processing', ['queued', 'processing']],
    ['review', ['needs_review', 'awaiting_approval']],
    ['confirmed', ['confirmed']],
    ['rejected', ['rejected']],
    ['failed', ['failed']],
  ] as const)('%s タブには %j の注文が入る', (tab, statuses) => {
    const all = [
      'queued',
      'processing',
      'needs_review',
      'awaiting_approval',
      'confirmed',
      'rejected',
      'failed',
    ] as const;
    expect(all.filter((status) => isInTab(status, tab))).toEqual(statuses);
  });

  it('タブごとの件数を数える', () => {
    const summaries = [
      orderSummary({ id: 'a', status: 'queued' }),
      orderSummary({ id: 'b', status: 'processing' }),
      orderSummary({ id: 'c', status: 'needs_review' }),
      orderSummary({ id: 'd', status: 'awaiting_approval' }),
      orderSummary({ id: 'e', status: 'awaiting_approval' }),
      orderSummary({ id: 'f', status: 'confirmed' }),
      orderSummary({ id: 'g', status: 'failed' }),
    ];
    expect(countByTab(summaries)).toEqual({
      all: 7,
      processing: 2,
      review: 3,
      confirmed: 1,
      rejected: 0,
      failed: 1,
    });
  });
});
