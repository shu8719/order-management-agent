import { expect, test } from '@playwright/test';
import { formatViolations, scan } from './scan';

test.describe('a11y @a11y', () => {
  for (const colorScheme of ['light', 'dark'] as const) {
    test(`トップ画面に axe の違反がない (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto('/');
      const results = await scan(page);
      expect(formatViolations(results), 'axe の違反 (id [impact] help / target / helpUrl)').toBe(
        '',
      );
    });
  }
});
