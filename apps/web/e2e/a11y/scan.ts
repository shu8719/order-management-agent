import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';

// 出現アニメーション (@starting-style、candidate-in、::details-content の transition) の途中は
// opacity が 1 未満で contrast が落ちる。::details-content の transition は document.getAnimations()
// に出ない (Chromium 156 で実測) ので、prefers-reduced-motion を emulate して動きを止め、
// 残りの animation は allSettled で待つ (cancel された animation の finished は reject する)
async function settleAnimations(page: Page): Promise<void> {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.evaluate(() =>
    Promise.allSettled(document.getAnimations().map((animation) => animation.finished)),
  );
}

export async function scan(page: Page) {
  await settleAnimations(page);
  return new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
}

// デモで映す用。違反ごとに id、深刻度、説明、対象、参照 URL を 1 塊にする
export function formatViolations(results: Awaited<ReturnType<typeof scan>>): string {
  return results.violations
    .map(
      (v) =>
        `${v.id} [${v.impact}] ${v.help}\n  ${v.nodes.map((n) => n.target.join(' ')).join('\n  ')}\n  ${v.helpUrl}`,
    )
    .join('\n');
}

// axe が判定できなかったもの (文字が短い、要素が重なる、など)。違反ではないが報告には出す。
export function formatIncomplete(results: Awaited<ReturnType<typeof scan>>): string {
  return results.incomplete
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
    .join('\n');
}
