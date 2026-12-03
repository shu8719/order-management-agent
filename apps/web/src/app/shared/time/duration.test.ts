import { formatDuration, formatWait } from './duration';

describe('formatWait (待ち時間)', () => {
  it.each([
    [0, '1分未満'],
    [59, '1分未満'],
    [60, '1分'],
    [12 * 60 + 30, '12分'],
    [3600, '1時間0分'],
    [3600 * 2 + 5 * 60, '2時間5分'],
  ])('%i 秒は「%s」', (seconds, text) => {
    expect(formatWait(seconds)).toBe(text);
  });
});

describe('formatDuration (平均処理時間)', () => {
  it.each([
    [45, '45秒'],
    [200, '3分20秒'],
    [3725, '1時間2分'],
  ])('%i 秒は「%s」', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text);
  });
});
