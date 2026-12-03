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
  // AIオフィス: 紙の注文番号、確認待ちの「!」、失敗の印、確認待ちの件数と待ち時間、パネルのリンク
  { fg: 'office-paper-text', bg: 'office-paper', min: 4.5 },
  { fg: 'outline', bg: 'state-waiting', min: 4.5 },
  { fg: 'text-inverse', bg: 'danger', min: 4.5 },
  { fg: 'state-waiting-text', bg: 'surface-raised', min: 4.5 },
  { fg: 'primary-strong', bg: 'surface-raised', min: 4.5 },
  { fg: 'bubble-border', bg: 'surface-raised', min: 3 },
  // 注文の確認: 確認が必要な箇所の黄色の面の上の文字
  { fg: 'highlight-text', bg: 'highlight-bg', min: 4.5 },
  { fg: 'text-primary', bg: 'highlight-bg', min: 4.5 },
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

  test('係の色は、状態の色 (作業中=青・確認待ち=橙・完了=緑) と色相が 20° 以上離れている', async ({
    page,
  }) => {
    await page.goto('/login');
    const tooClose = await page.evaluate(() => {
      const probe = document.createElement('div');
      document.body.append(probe);
      function hue(token: string): number {
        probe.style.color = `oklch(from var(--s-color-${token}) l c h)`;
        const match = /oklch\(\S+ \S+ (\S+)\)/.exec(getComputedStyle(probe).color);
        if (!match) throw new Error(`--s-color-${token} の色相が読めない`);
        return Number(match[1]);
      }
      const agents = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'];
      const states = ['working', 'waiting', 'done'];
      const result = agents.flatMap((agent) =>
        states.flatMap((state) => {
          const diff = Math.abs(hue(`agent-${agent}`) - hue(`state-${state}`)) % 360;
          const distance = Math.min(diff, 360 - diff);
          return distance < 20 ? [`${agent} / ${state}: ${Math.round(distance)}°`] : [];
        }),
      );
      probe.remove();
      return result;
    });
    expect(tooClose).toEqual([]);
  });
});
