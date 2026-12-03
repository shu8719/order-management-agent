import { parseThemePreference } from './theme';

describe('parseThemePreference', () => {
  it.each(['light', 'dark'] as const)('%s はそのまま', (value) => {
    expect(parseThemePreference(value)).toBe(value);
  });

  it.each([null, '', 'system', 'blue', 1])('知らない値 (%s) は system', (value) => {
    expect(parseThemePreference(value)).toBe('system');
  });
});
