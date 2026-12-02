import { assigneeOf, formatYen } from './order-labels';

describe('assigneeOf (一覧の担当)', () => {
  it.each([
    ['matching', 'needs_review', '照合係'],
    ['extraction', 'queued', '読取係'],
    ['reply', 'processing', '回答係'],
    ['done', 'awaiting_approval', '課長'],
    ['done', 'confirmed', '—'],
    ['done', 'rejected', '—'],
    ['extraction', 'failed', '—'],
  ] as const)('stage=%s・status=%s の担当は %s', (stage, status, name) => {
    expect(assigneeOf({ stage, status })).toBe(name);
  });
});

describe('formatYen', () => {
  it('3 桁ごとに区切り、無ければ —', () => {
    expect(formatYen(48600)).toBe('¥48,600');
    expect(formatYen(null)).toBe('—');
  });
});
