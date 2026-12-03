/** 利用者が選んだ配色。system は OS の設定に合わせる (保存しない)。 */
export type ThemePreference = 'system' | 'light' | 'dark';

/** localStorage の key。index.html の初期化スクリプトも同じ key を読む。 */
export const themeStorageKey = 'juhacchu-ai:theme';

/** 保存した値を検証する。light と dark 以外は system として扱う。 */
export function parseThemePreference(value: unknown): ThemePreference {
  return value === 'light' || value === 'dark' ? value : 'system';
}
