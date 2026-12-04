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
  // AIオフィス: 確認待ちの「!」、失敗の印、確認待ちの件数と待ち時間、パネルのリンク
  { fg: 'outline', bg: 'state-waiting', min: 4.5 },
  { fg: 'text-inverse', bg: 'outline', min: 4.5 },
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

  // SWEETIE 16 (primitives.css の --p-color-sweetie-*)
  const sweetie16 = [
    '#1a1c2c', '#5d275d', '#b13e53', '#ef7d57', '#ffcd75', '#a7f070', '#38b764', '#257179',
    '#29366f', '#3b5dc9', '#41a6f6', '#73eff7', '#f4f4f4', '#94b0c2', '#566c86', '#333c57',
  ]; // prettier-ignore
  const yellowAndOrange = ['#ffcd75', '#ef7d57'];

  /** 全 --s-color-* を、Light / Dark それぞれの画素 (sRGB と不透明度) として読む。 */
  async function resolveColorTokens(page: Page) {
    return page.evaluate(() => {
      const holder = document.createElement('div');
      holder.style.color = '#ff00ff';
      const probe = document.createElement('div');
      holder.append(probe);
      document.body.append(holder);
      const canvas = document.createElement('canvas');
      canvas.width = 1;
      canvas.height = 1;
      const context = canvas.getContext('2d', { willReadFrequently: true });
      if (!context) throw new Error('canvas が使えない');
      const sentinel = '#ff00ff';
      const sentinelColor = 'rgb(255, 0, 255)';
      const style = getComputedStyle(document.documentElement);
      const names = [...style].filter((name) => name.startsWith('--s-color-'));
      const result = names.map((name) => {
        probe.style.color = `var(${name})`;
        context.clearRect(0, 0, 1, 1);
        // 解けない token は color が親の sentinel (洋紅) を引き継ぐ。canvas も毎回 sentinel に戻し、前の token の色を使い回さない
        const resolved = getComputedStyle(probe).color;
        if (resolved === sentinelColor) throw new Error(`${name} が色として解けない`);
        context.fillStyle = sentinel;
        context.fillStyle = resolved;
        context.fillRect(0, 0, 1, 1);
        const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
        return { name: name.slice('--s-color-'.length), rgb: [r!, g!, b!], alpha: a! / 255 };
      });
      holder.remove();
      return result;
    });
  }

  const hex = (rgb: readonly number[]) =>
    `#${rgb.map((v) => v.toString(16).padStart(2, '0')).join('')}`;
  const near = (rgb: readonly number[], target: string, tolerance: number) =>
    [1, 3, 5].every(
      (i, channel) => Math.abs(rgb[channel]! - parseInt(target.slice(i, i + 2), 16)) <= tolerance,
    );

  for (const colorScheme of ['light', 'dark'] as const) {
    test(`--s-color-* は SWEETIE 16 の 16 色 (か、その透明度違い) だけ (${colorScheme})`, async ({
      page,
    }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto('/login');
      const tokens = await resolveColorTokens(page);
      expect(tokens.length, '読めた --s-color-* の数').toBeGreaterThan(40);
      const outside = tokens
        .filter(({ rgb, alpha }) => {
          // 透明度違いは、不透明度で丸めた画素なので少しの誤差を許す
          const tolerance = alpha < 1 ? 4 : 0;
          return !sweetie16.some((color) => near(rgb, color, tolerance));
        })
        .map(({ name, rgb }) => `${name}: ${hex(rgb)}`);
      expect(outside, '16 色の外の色').toEqual([]);
    });

    test(`黄色とオレンジは、確認待ちの token (state-waiting*・warning*・highlight*) だけが使う (${colorScheme})`, async ({
      page,
    }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto('/login');
      const tokens = await resolveColorTokens(page);
      const misuse = tokens
        .filter(({ rgb }) => yellowAndOrange.some((color) => near(rgb, color, 4)))
        .map(({ name }) => name)
        .filter((name) => !/^(state-waiting|warning|highlight)/.test(name));
      expect(misuse, '確認待ち以外で黄色・オレンジを使っている token').toEqual([]);
    });
  }

  test('角は 2〜4px、影は硬く、カード・パネルの枠は 2px', async ({ page }) => {
    await page.goto('/login');
    const values = await page.evaluate(() => {
      const probe = document.createElement('div');
      document.body.append(probe);
      const read = (property: string, token: string) => {
        probe.style.cssText = `${property}: var(${token})`;
        return getComputedStyle(probe).getPropertyValue(property);
      };
      const out = {
        radius: ['xs', 'sm', 'md', 'lg'].map((size) =>
          Number.parseFloat(read('border-top-left-radius', `--s-radius-${size}`)),
        ),
        shadows: ['sm', 'md', 'soft', 'lg', 'hard-sm', 'hard-md'].map((size) =>
          read('box-shadow', `--s-shadow-${size}`),
        ),
        thickPx: (() => {
          probe.style.cssText = 'border-top: var(--s-border-width-thick) solid';
          return getComputedStyle(probe).borderTopWidth;
        })(),
      };
      probe.remove();
      return out;
    });
    for (const radius of values.radius) {
      expect(radius).toBeGreaterThanOrEqual(2);
      expect(radius).toBeLessThanOrEqual(4);
    }
    // 影は「色 0 y 0 0」: ぼかし・広がりが 0 で、下に 3px か 4px ずらすだけ
    for (const shadow of values.shadows) {
      expect(shadow).toMatch(/^rgb\(\d+, \d+, \d+\) 0px [34]px 0px 0px$/);
    }
    expect(values.thickPx).toBe('2px');
  });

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

  for (const colorScheme of ['light', 'dark'] as const) {
    test(`係の色は、状態の色 (作業中=青・確認待ち=橙・完了=緑) と色相が 20° 以上離れている (${colorScheme})`, async ({
      page,
    }) => {
      await page.emulateMedia({ colorScheme });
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
  }
});
