import { latestUpdatedAt } from './order-summary';

describe('latestUpdatedAt', () => {
  it('注文がなければ null', () => {
    expect(latestUpdatedAt([])).toBeNull();
  });

  it('updatedAt の最新値を返す (文字列の並びではなく時刻で比べる)', () => {
    expect(
      latestUpdatedAt([
        { updatedAt: '2026-12-02T09:00:00+09:00' },
        { updatedAt: '2026-12-02T00:30:00Z' },
        { updatedAt: '2026-12-02T08:59:00+09:00' },
      ]),
    ).toBe('2026-12-02T00:30:00Z');
  });
});
