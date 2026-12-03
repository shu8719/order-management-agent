import { expect, test, type Page } from '@playwright/test';
import { adminBaseURL, adminRoutes } from '../support/routes';
import { formatViolations, scan } from './scan';

// admin にだけ出る操作 (品番マスタの CSV 登録、在庫の取り込み、設定の変更・招待・停止) を、
// axe と幅 640px (ページズーム 200%) で確かめる
test.skip(
  adminBaseURL === null,
  'admin のビルドが無い (PLAYWRIGHT_TEST_BASE_URL を相手にしている)',
);

const stockCsv = ['品番,在庫数', 'HB-M8-30,999', 'ZZ-9,5', 'HN-M8,abc'].join('\n');

async function expectNoViolations(page: Page) {
  const results = await scan(page);
  expect(formatViolations(results), 'axe の違反 (id [impact] help / target / helpUrl)').toBe('');
}

async function openImportReview(page: Page) {
  await page.goto(`${adminBaseURL}/master`);
  await page.getByRole('button', { name: '在庫を取り込む' }).click();
  const dialog = page.getByRole('dialog', { name: '在庫を取り込む' });
  await dialog.getByLabel('在庫表のファイル（CSV・Excel）').setInputFiles({
    name: 'stock.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(stockCsv),
  });
  await dialog.getByRole('button', { name: '差分を見る' }).click();
  await expect(dialog.getByRole('table', { name: '在庫の差分' })).toBeVisible();
  return dialog;
}

test.describe('admin の操作 @a11y', () => {
  for (const colorScheme of ['light', 'dark'] as const) {
    for (const path of adminRoutes) {
      test(`admin の ${path} に axe の違反がない (${colorScheme})`, async ({ page }) => {
        await page.emulateMedia({ colorScheme });
        await page.goto(`${adminBaseURL}${path}`);
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        await expect(page.getByRole('main').getByRole('button').first()).toBeVisible();
        await expectNoViolations(page);
      });
    }

    test(`在庫の取り込みの差分の確認に axe の違反がない (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await openImportReview(page);
      await expectNoViolations(page);
    });
  }
});

test.describe('admin の操作 @contract', () => {
  test.use({ viewport: { width: 640, height: 400 } });

  for (const path of adminRoutes) {
    test(`admin の ${path} は幅 640px でもページ全体が横スクロールしない`, async ({ page }) => {
      await page.goto(`${adminBaseURL}${path}`);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow).toBeLessThanOrEqual(0);
    });
  }

  test('在庫の取り込みの差分は、幅 640px でもダイアログが横スクロールしない', async ({ page }) => {
    const dialog = await openImportReview(page);
    const overflow = await dialog.evaluate((element) => element.scrollWidth - element.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
});
