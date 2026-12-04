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
