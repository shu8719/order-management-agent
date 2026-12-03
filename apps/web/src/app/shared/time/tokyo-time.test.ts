import {
  exportFileName,
  formatMonthDay,
  formatTokyoDateTime,
  formatTokyoTime,
  tokyoDateOf,
} from './tokyo-time';

describe('formatTokyoDateTime', () => {
  it('UTC の時刻を東京の「月/日 時:分」で出す', () => {
    expect(formatTokyoDateTime('2026-12-02T00:41:00Z')).toBe('12/2 9:41');
  });

  it('分は 2 桁にし、日付をまたぐ', () => {
    expect(formatTokyoDateTime('2026-12-31T15:05:00Z')).toBe('1/1 0:05');
  });
});

describe('formatTokyoTime', () => {
  it('UTC の時刻を東京の「時:分」で出す', () => {
    expect(formatTokyoTime('2026-12-02T00:59:00Z')).toBe('9:59');
    expect(formatTokyoTime('2026-12-01T15:05:00Z')).toBe('0:05');
  });
});

describe('formatMonthDay', () => {
  it('日付を「月/日」で出す', () => {
    expect(formatMonthDay('2026-12-08')).toBe('12/8');
  });
});

describe('tokyoDateOf', () => {
  it('ISO 8601 の時刻を、東京の日付 (YYYY-MM-DD) にする', () => {
    expect(tokyoDateOf('2026-12-02T14:59:59Z')).toBe('2026-12-02');
    expect(tokyoDateOf('2026-12-02T15:00:00Z')).toBe('2026-12-03');
  });
});

describe('exportFileName', () => {
  it('CSV の出力の時刻 (東京) から、サーバーと同じ juchu-YYYYMMDD-HHMM.csv を作る', () => {
    expect(exportFileName('2026-12-02T00:05:00Z')).toBe('juchu-20261202-0905.csv');
    expect(exportFileName('2026-12-31T15:00:59.123Z')).toBe('juchu-20270101-0000.csv');
  });
});
