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

// 紙の札は room-layout.ts の paperTag.maxWidth (60px) の予算に収まり、キャラ・「!」・部屋の外に掛からない。
// 札の幅は max-inline-size で切られた値ではなく、切らない自然な幅で測る (切られた値は予算を超えられないので、
// 測っても何も確かめられない)。5 桁の受付番号 (小さい字) でも、いちばん幅の広い数字でも
test.describe('paper tags @contract', () => {
  const settle = async (page: import('@playwright/test').Page) => {
    await page.goto('/');
    await expect(page.locator('img[src*="room-"]')).toBeVisible();
    await expect(page.locator('.room-paper-tag').first()).toBeAttached();
    // 紙が机へ着くまで (Motion の移動) 待つ。位置が 2 回続けて同じなら着いたとする
    let previous = '';
    await expect
      .poll(async () => {
        const now = await page.evaluate(() =>
          [...document.querySelectorAll('.room-paper-tag')]
            .map((tag) => JSON.stringify(tag.getBoundingClientRect()))
            .join(),
        );
        const settled = now === previous;
        previous = now;
        return settled;
      })
      .toBe(true);
  };

  test('札の自然な幅が、予算 (--s-size-scene-tag-max = paperTag.maxWidth = 60px) に収まる', async ({
    page,
  }) => {
    await settle(page);
    const { budget, widths } = await page.evaluate(() => {
      const probe = document.createElement('div');
      probe.style.inlineSize = 'var(--s-size-scene-tag-max)';
      document.body.append(probe);
      const budget = probe.getBoundingClientRect().width;
      probe.remove();
      const widths: Record<string, number> = {};
      for (const tag of document.querySelectorAll<HTMLElement>('.room-paper-tag')) {
        tag.style.maxInlineSize = 'none';
        for (const text of ['#1042', '#8888', '#10000', '#88888']) {
          tag.textContent = text;
          tag.dataset['compact'] = String(text.length >= 6);
          widths[text] = Math.max(widths[text] ?? 0, tag.getBoundingClientRect().width);
        }
      }
      return { budget, widths };
    });
    expect(budget, '--s-size-scene-tag-max は paperTag.maxWidth').toBe(60);
    expect(Object.keys(widths)).toHaveLength(4);
    for (const [text, width] of Object.entries(widths)) {
      expect(width, `${text} の自然な幅`).toBeGreaterThan(30);
      expect(width, `${text} の自然な幅`).toBeLessThanOrEqual(60);
    }
  });

  for (const text of ['#1042', '#8888', '#10000', '#88888']) {
    test(`${text} の札は、部屋の中に収まり、キャラと「!」に掛からない`, async ({ page }) => {
      await settle(page);
      const problems = await page.evaluate((label) => {
        const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
        const obstacles = [...document.querySelectorAll('.room-sprite, .room-alert')].map((el) =>
          el.getBoundingClientRect(),
        );
        const found: string[] = [];
        const tags = document.querySelectorAll<HTMLElement>('.room-paper-tag');
        for (const tag of tags) {
          tag.style.maxInlineSize = 'none';
          tag.textContent = label;
          tag.dataset['compact'] = String(label.length >= 6);
          const r = tag.getBoundingClientRect();
          const desk = tag.closest('.room-paper')?.getAttribute('data-desk');
          if (
            r.left < scene.left ||
            r.right > scene.right ||
            r.top < scene.top ||
            r.bottom > scene.bottom
          )
            found.push(`${desk}: 部屋の外`);
          for (const o of obstacles) {
            const overlap =
              r.left < o.right && r.right > o.left && r.top < o.bottom && r.bottom > o.top;
            if (overlap) found.push(`${desk}: キャラか「!」に掛かる`);
          }
        }
        return [tags.length > 0 ? '' : '札が無い', ...found].filter(Boolean);
      }, text);
      expect(problems).toEqual([]);
    });
  }

  test('課長の机の先頭の紙は、机の場所 (部屋の x=690) にあり、札は紙の左に付く', async ({
    page,
  }) => {
    await settle(page);
    const manager = page.locator('.room-paper[data-desk="manager"]').first();
    await expect(manager).toBeAttached();
    const { image, tag } = await manager.evaluate((paper) => {
      const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
      const img = paper.querySelector('.room-paper-image')!.getBoundingClientRect();
      const label = paper.querySelector('.room-paper-tag')!.getBoundingClientRect();
      return { image: img.left - scene.left, tag: label.right - scene.left };
    });
    expect(image).toBe(690);
    expect(tag).toBeLessThanOrEqual(image);
  });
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
