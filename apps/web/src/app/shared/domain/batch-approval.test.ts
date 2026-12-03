import { orderSummary } from '../../../test/order-summary';
import { batchSelectable } from './batch-approval';

describe('batchSelectable (まとめて承認に選べる注文)', () => {
  it('batchApprovable が true の注文だけを選べる', () => {
    const summaries = [
      orderSummary({ id: 'ok', stage: 'done', status: 'awaiting_approval', batchApprovable: true }),
      // 途中で止まって人が直した注文は、最終承認待ちでも batchApprovable が false
      orderSummary({
        id: 'fixed',
        stage: 'done',
        status: 'awaiting_approval',
        batchApprovable: false,
      }),
      orderSummary({
        id: 'stopped',
        stage: 'matching',
        status: 'needs_review',
        batchApprovable: false,
      }),
    ];
    expect(summaries.filter(batchSelectable).map((s) => s.id)).toEqual(['ok']);
  });

  it('batchApprovable だけで決め、ほかの属性は見ない', () => {
    expect(
      batchSelectable(orderSummary({ id: 'a', status: 'processing', batchApprovable: true })),
    ).toBe(true);
  });
});
