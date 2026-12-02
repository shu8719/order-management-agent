import { expect, test, type Page } from '@playwright/test';

// Semantic token の色の組み合わせが、WCAG のコントラスト比を満たすことを確かめる。
// 文字は 4.5:1 (1.4.3)、境界・focus・主ボタンの面は 3:1 (1.4.11)。

interface Pair {
  readonly fg: string;
  readonly bg: string;
  readonly min: number;
}

const surfaces = ['surface-base', 'surface-raised', 'surface-sunken'];

const pairs: readonly Pair[] = [
  ...['text-primary', 'text-secondary', 'text-tertiary'].flatMap((fg) =>
    surfaces.map((bg) => ({ fg, bg, min: 4.5 })),
  ),
  { fg: 'primary-contrast', bg: 'primary', min: 4.5 },
  { fg: 'primary-contrast', bg: 'primary-strong', min: 4.5 },
  { fg: 'primary', bg: 'surface-raised', min: 4.5 },
  { fg: 'nav-text', bg: 'nav-bg', min: 4.5 },
  { fg: 'nav-text-muted', bg: 'nav-bg', min: 4.5 },
  { fg: 'nav-text', bg: 'nav-active-bg', min: 4.5 },
  ...['working', 'waiting', 'done', 'idle'].map((state) => ({
    fg: `state-${state}-text`,
    bg: `state-${state}-bg`,
    min: 4.5,
  })),
  ...['success', 'warning', 'danger', 'info'].map((status) => ({
    fg: `${status}-text`,
    bg: `${status}-bg`,
    min: 4.5,
  })),
  ...['border-control', 'focus', 'primary'].flatMap((fg) =>
    ['surface-base', 'surface-raised'].map((bg) => ({ fg, bg, min: 3 })),
  ),
  { fg: 'nav-focus', bg: 'nav-bg', min: 3 },
];

/** token の色を、canvas に塗って sRGB の画素として読み、相対輝度のコントラスト比を返す。 */
async function contrastRatios(page: Page, list: readonly Pair[]) {
  return page.evaluate((items) => {
    const probe = document.createElement('div');
    document.body.append(probe);
    const canvas = document.createElement('canvas');
    canvas.width = 1;
    canvas.height = 1;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) throw new Error('canvas が使えない');

    function rgb(token: string): number[] {
      probe.style.color = `var(--s-color-${token})`;
      const color = getComputedStyle(probe).color;
      if (color === '') throw new Error(`--s-color-${token} が無い`);
      context!.clearRect(0, 0, 1, 1);
      context!.fillStyle = color;
      context!.fillRect(0, 0, 1, 1);
      return [...context!.getImageData(0, 0, 1, 1).data.slice(0, 3)];
    }
    function luminance(token: string): number {
      const [r, g, b] = rgb(token).map((v) => {
        const c = v / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
    }
    const result = items.map(({ fg, bg, min }) => {
      const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
      const ratio = (hi! + 0.05) / (lo! + 0.05);
      return { pair: `${fg} / ${bg}`, ratio: Math.round(ratio * 100) / 100, min };
    });
    probe.remove();
    return result;
  }, list);
}

test.describe('tokens @contract', () => {
  for (const colorScheme of ['light', 'dark'] as const) {
    test(`Semantic token の色がコントラスト比を満たす (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto('/login');
      const results = await contrastRatios(page, pairs);
      const failures = results.filter(({ ratio, min }) => ratio < min);
      expect(failures, 'コントラスト比の足りない組み合わせ').toEqual([]);
    });
  }

  test('状態の色と係の色の Semantic token がある', async ({ page }) => {
    await page.goto('/login');
    const missing = await page.evaluate(() => {
      const names = [
        ...['working', 'waiting', 'done', 'idle'].flatMap((s) => [
          `--s-color-state-${s}`,
          `--s-color-state-${s}-bg`,
          `--s-color-state-${s}-text`,
        ]),
        '--s-color-state-waiting-glow',
        ...['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'].map(
          (agent) => `--s-color-agent-${agent}`,
        ),
        '--s-font-family-display',
        '--s-font-family-body',
      ];
      const style = getComputedStyle(document.documentElement);
      return names.filter((name) => style.getPropertyValue(name).trim() === '');
    });
    expect(missing).toEqual([]);
  });
});
