import { expect, test } from '@playwright/test';
import { appRoutes } from '../support/routes';

// 幅 1280px の画面をページズーム 200% にしたときの CSS px の幅 (640px) で、
// ページ全体に横スクロールが出ないことを確かめる (WCAG 1.4.10)。
test.describe('layout @contract', () => {
  test.use({ viewport: { width: 640, height: 400 } });

  for (const path of appRoutes) {
    test(`${path} は幅 640px でもページ全体が横スクロールしない`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow).toBeLessThanOrEqual(0);
    });
  }
});

// ドット絵の部屋は、ノート PC の幅 (1280px) でも絵のまま (カードに落ちない)。右のパネルが部屋の下へ折り返す
test.describe('office room @contract', () => {
  for (const width of [1280, 1366]) {
    test(`/ は幅 ${width}px で部屋の絵を出す (768px のまま)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/');
      const list = page.getByRole('list', { name: '係の状態' });
      await expect(list).toBeVisible();
      const art = page.locator('img[src*="room-"]');
      await expect(art).toBeVisible();
      expect((await art.boundingBox())?.width).toBe(768);
    });
  }
});

// 紙の札は room-layout.ts の paperTag.maxWidth (48px) の予算に収まる。5 桁の受付番号 (#10000) でも
test('5 桁の受付番号の札も、paperTag.maxWidth (48px) に収まる', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('img[src*="room-"]')).toBeVisible();
  // 部屋の紙 (.room-paper) の中に、札を足して測る。紙が無ければ測れないので失敗させる
  await expect(page.locator('.room-paper').first()).toBeAttached();
  const { budget, widths } = await page.evaluate(() => {
    const host = document.querySelector('.room-paper');
    if (!host) throw new Error('.room-paper が無い');
    const widths = ['#1042', '#10000', '#99999'].map((text) => {
      const tag = document.createElement('span');
      tag.className = 'room-paper-tag';
      tag.textContent = text;
      if (text.length >= 6) tag.dataset['compact'] = 'true';
      host.append(tag);
      const width = tag.getBoundingClientRect().width;
      tag.remove();
      return width;
    });
    const probe = document.createElement('div');
    probe.style.inlineSize = 'var(--s-size-scene-tag-max)';
    document.body.append(probe);
    const budget = probe.getBoundingClientRect().width;
    probe.remove();
    return { budget, widths };
  });
  expect(budget, '--s-size-scene-tag-max は paperTag.maxWidth').toBe(48);
  for (const width of widths) {
    expect(width).toBeGreaterThan(0);
    expect(width).toBeLessThanOrEqual(48);
  }
});

// 画面の並びは、AIオフィスの幅 (コンテナ) で変わる。部屋の絵の幅 (772px = 768px + 枠) より狭ければ、
// 部屋はカードになり、確認待ち → 部屋 → 活動ログの順に積む
test.describe('office layout @contract', () => {
  async function fitOfficeWidth(page: import('@playwright/test').Page, width: number) {
    await page.setViewportSize({ width: 1200, height: 900 });
    await page.goto('/');
    await expect(page.getByRole('list', { name: '係の状態' })).toBeVisible();
    const chrome = await page.evaluate(
      () => window.innerWidth - (document.querySelector('.office-page')?.clientWidth ?? 0),
    );
    await page.setViewportSize({ width: width + chrome, height: 900 });
  }

  const top = (page: import('@playwright/test').Page, name: string | RegExp) =>
    page
      .getByRole('region', { name })
      .evaluate((element) => element.getBoundingClientRect().top + window.scrollY);

  test('office layout at the room breakpoint and on phones', async ({ page }) => {
    await fitOfficeWidth(page, 772);
    await expect(page.locator('img[src*="room-"]')).toBeVisible();
    expect(await top(page, /^確認待ち/)).toBeGreaterThanOrEqual(await top(page, 'オフィス'));

    await fitOfficeWidth(page, 771);
    await expect(page.locator('img[src*="room-"]')).toBeHidden();
    expect(await top(page, /^確認待ち/)).toBeLessThan(await top(page, 'オフィス'));
    expect(await top(page, '活動ログ')).toBeGreaterThan(await top(page, 'オフィス'));
  });

  test('on a phone the review panel comes first, the room next, the activity log last', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await expect(page.getByRole('list', { name: '係の状態' })).toBeVisible();
    const [review, room, log] = await Promise.all([
      top(page, /^確認待ち/),
      top(page, 'オフィス'),
      top(page, '活動ログ'),
    ]);
    expect(review).toBeLessThan(room);
    expect(room).toBeLessThan(log);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
});
