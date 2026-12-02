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

  test('フォントを同梱し、外部のドメインへリクエストしない', async ({ page, baseURL }) => {
    const origin = new URL(baseURL ?? 'http://localhost').origin;
    const external: string[] = [];
    page.on('request', (request) => {
      const url = new URL(request.url());
      if (url.protocol.startsWith('http') && url.origin !== origin) external.push(request.url());
    });
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    // document.fonts.check() は該当する FontFace が無くても true を返すので、読み込んだ FontFace を数える
    const roundedLoaded = await page.evaluate(async () => {
      await document.fonts.load('700 1em "M PLUS Rounded 1c"', 'AIオフィス');
      return [...document.fonts].some(
        (face) =>
          face.family.replaceAll('"', '') === 'M PLUS Rounded 1c' &&
          face.weight === '700' &&
          face.status === 'loaded',
      );
    });
    expect(roundedLoaded, 'M PLUS Rounded 1c (700) が読み込まれている').toBe(true);
    expect(external, '外部のドメインへのリクエスト').toEqual([]);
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
