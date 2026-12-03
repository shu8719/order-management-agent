import { expect, test } from '@playwright/test';
import { appRoutes } from '../support/routes';
import { formatViolations, scan } from './scan';

test.describe('a11y @a11y', () => {
  for (const path of appRoutes) {
    for (const colorScheme of ['light', 'dark'] as const) {
      test(`${path} に axe の違反がない (${colorScheme})`, async ({ page }) => {
        await page.emulateMedia({ colorScheme });
        await page.goto(path);
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        const results = await scan(page);
        expect(formatViolations(results), 'axe の違反 (id [impact] help / target / helpUrl)').toBe(
          '',
        );
      });
    }
  }
});
