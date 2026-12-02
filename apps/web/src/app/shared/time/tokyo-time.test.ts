import { formatTokyoDateTime } from './tokyo-time';

describe('formatTokyoDateTime', () => {
  it('UTC の時刻を東京の「月/日 時:分」で出す', () => {
    expect(formatTokyoDateTime('2026-12-02T00:41:00Z')).toBe('12/2 9:41');
  });

  it('分は 2 桁にし、日付をまたぐ', () => {
    expect(formatTokyoDateTime('2026-12-31T15:05:00Z')).toBe('1/1 0:05');
  });
});
