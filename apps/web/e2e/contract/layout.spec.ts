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
