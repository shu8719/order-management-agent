import type { OrderSummary } from '../app/shared/data/data-source';

/** テスト用の注文の要約。必要な属性だけを上書きする。 */
export function orderSummary(overrides: Partial<OrderSummary> & { id: string }): OrderSummary {
  return {
    receiptNo: 1000,
    customerName: '架空工業',
    receivedAt: '2026-12-02T00:00:00Z',
    source: 'upload',
    lineCount: 1,
    amount: null,
    stage: 'intake',
    status: 'processing',
    progressText: null,
    reviewReason: null,
    updatedAt: '2026-12-02T00:00:00Z',
    batchApprovable: false,
    version: 1,
    ...overrides,
  };
}
