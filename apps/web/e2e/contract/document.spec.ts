import { expect, test } from '@playwright/test';

test.describe('document @contract', () => {
  test('console に error も warning も出ない', async ({ page }) => {
    const messages: string[] = [];
    page.on('console', (message) => {
      if (message.type() === 'error' || message.type() === 'warning') {
        messages.push(`${message.type()}: ${message.text()}`);
      }
    });
    page.on('pageerror', (error) => messages.push(`pageerror: ${error.message}`));
    await page.goto('/');
    await expect(page.locator('#root > *')).toBeVisible();
    expect(messages).toEqual([]);
  });

  test('document 全体で @layer の外に rule がない (component CSS も含む)', async ({ page }) => {
    await page.goto('/');
    const unlayered = await page.evaluate(() =>
      [...document.styleSheets]
        .flatMap((s) => [...s.cssRules])
        .filter(
          (r) =>
            !(
              r instanceof CSSLayerStatementRule ||
              r instanceof CSSLayerBlockRule ||
              r instanceof CSSPropertyRule ||
              r instanceof CSSImportRule ||
              r instanceof CSSFontFaceRule ||
              r instanceof CSSKeyframesRule
            ),
        )
        .map((r) => r.cssText.slice(0, 80)),
    );
    expect(unlayered, 'component CSS は @layer components { } の中に書く').toEqual([]);
  });
});
