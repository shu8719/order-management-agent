import type { OrderSummary } from './data-source';
import { createFixtureDataSource } from './fixture-data-source';

const summary: OrderSummary = {
  id: 'order-1',
  receiptNo: 1042,
  customerName: '架空工業',
  receivedAt: '2026-12-02T00:00:00Z',
  source: 'upload',
  lineCount: 3,
  amount: 12000,
  stage: 'matching',
  status: 'needs_review',
  progressText: null,
  reviewReason: '品番の候補が2件',
  updatedAt: '2026-12-02T00:05:00Z',
  batchApprovable: false,
  version: 1,
};

describe('createFixtureDataSource', () => {
  it('役割を渡さなければ approver の利用者を返す', () => {
    expect(createFixtureDataSource().getCurrentUser().role).toBe('approver');
  });

  it.each(['admin', 'approver', 'viewer'] as const)('{ role: %s } の利用者を返す', (role) => {
    const user = createFixtureDataSource({ role }).getCurrentUser();
    expect(user.role).toBe(role);
    expect(user.displayName).not.toBe('');
    expect(user.tenantName).not.toBe('');
  });

  it('注文の要約・数字・活動ログの購読は、既定で空の値をすぐに渡す', () => {
    const dataSource = createFixtureDataSource();
    const summaries = vi.fn();
    const stats = vi.fn();
    const activity = vi.fn();
    dataSource.subscribeOrderSummaries(summaries);
    dataSource.subscribeStats(stats);
    dataSource.subscribeActivity(activity);
    expect(summaries).toHaveBeenCalledWith([]);
    expect(stats).toHaveBeenCalledWith(null);
    expect(activity).toHaveBeenCalledWith([]);
  });

  it('渡した注文の要約を購読で返す', () => {
    const listener = vi.fn();
    createFixtureDataSource({ orderSummaries: [summary] }).subscribeOrderSummaries(listener);
    expect(listener).toHaveBeenCalledWith([summary]);
  });

  it('購読をやめる関数を返す', () => {
    const unsubscribe = createFixtureDataSource().subscribeOrderSummaries(() => undefined);
    expect(() => unsubscribe()).not.toThrow();
  });
});
