import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import layout from '../../src/assets/office/layout.json' with { type: 'json' };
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
      const art = page.locator('img.room-back');
      await expect(art).toBeVisible();
      expect((await art.boundingBox())?.width).toBe(768);
      expect((await art.boundingBox())?.height).toBe(640);
    });
  }

  // 重なりの順は 奥 → 人 → 手前 → 「!」→ 紙 → 吹き出し → 「動きを止める」(z-index が小から大へ)
  test('/ は 奥 → 人 → 手前 → 紙 → 吹き出し → 「動きを止める」の順に重なる', async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
    const order = await page.evaluate(() =>
      [
        '.room-back',
        '.room-sprite',
        '.room-front',
        '.room-alert',
        '.room-papers',
        '.crew-list',
        '.room-pause',
      ].map((selector) => Number(getComputedStyle(document.querySelector(selector)!).zIndex)),
    );
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(new Set(order).size).toBe(order.length);
  });

  // 座った姿の枠は layout.json の seat と同じ位置・大きさ (reset.css の img { block-size: auto } に負けて 64×64 に縮むと、頭や体が切れる)
  test('座った姿の枠は、layout.json の seat (64×128) と部屋の中の同じ位置にある', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
    const boxes = await page.evaluate(() => {
      const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
      return [...document.querySelectorAll('.room-sprite')].map((el) => {
        const r = el.getBoundingClientRect();
        return [r.left - scene.left, r.top - scene.top, r.width, r.height];
      });
    });
    const expected = Object.values(layout.people).map(({ seat }) => [
      seat.left,
      seat.top,
      seat.width,
      seat.height,
    ]);
    expect(boxes).toEqual(expected);
  });

  // 紙・吹き出し・「!」・「動きを止める」を隠すと、奥 + 人 (1 コマ目) + 手前は、承認された見本の絵と 1 画素も違わない
  for (const [scheme, preview] of [
    ['light', 'room-day.png'],
    ['dark', 'room-night.png'],
  ] as const) {
    test(`部屋だけを撮ると、見本の ${preview} と画素が一致する (${scheme})`, async ({ page }) => {
      await page.setViewportSize({ width: 1366, height: 900 });
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: 'reduce' });
      await page.goto('/');
      await expect(page.locator('img.room-back')).toBeVisible();
      await page.addStyleTag({
        content: `.room-papers, .crew-list, .room-pause, .room-alert { display: none !important; }
          .office-room-scene { position: fixed !important; inset: 0 auto auto 0 !important; z-index: 99999 !important; }`,
      });
      const shot = await page.screenshot({ clip: { x: 0, y: 0, width: 768, height: 640 } });
      const expected = readFileSync(
        resolve(process.cwd(), '../../docs/superpowers/plans/pixel-office-v3-preview', preview),
      );
      const differing = await page.evaluate(
        async ([a, b]) => {
          const decode = async (base64: string) => {
            const bitmap = await createImageBitmap(
              await (await fetch(`data:image/png;base64,${base64}`)).blob(),
            );
            const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
            const context = canvas.getContext('2d')!;
            context.drawImage(bitmap, 0, 0);
            return context.getImageData(0, 0, bitmap.width, bitmap.height);
          };
          const [x, y] = [await decode(a!), await decode(b!)];
          if (x.width !== y.width || x.height !== y.height) return -1;
          let count = 0;
          for (let i = 0; i < x.data.length; i += 4) {
            if (
              x.data[i] !== y.data[i] ||
              x.data[i + 1] !== y.data[i + 1] ||
              x.data[i + 2] !== y.data[i + 2]
            )
              count += 1;
          }
          return count;
        },
        [shot.toString('base64'), expected.toString('base64')],
      );
      expect(differing).toBe(0);
    });
  }

  // 吹き出しは 231×80 の固定。中身 (「ほか N 件」が付く場合も) が枠の下端を越えず、しっぽの先は layout.json の位置に届く
  test('吹き出しの中身は 80px の枠に収まり、しっぽの先は layout.json のとおり', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
    const tails = Object.values(layout.people).map(({ bubble }) => bubble.tail.x);
    const result = await page.evaluate((tailXs) => {
      const problems: string[] = [];
      [...document.querySelectorAll<HTMLElement>('.crew-bubble')].forEach((li, index) => {
        const box = li.getBoundingClientRect();
        if (box.width !== 231 || box.height !== 80)
          problems.push(`${index}: 大きさ ${box.width}×${box.height}`);
        const tail = li.querySelector('.crew-tail')!.getBoundingClientRect();
        const tip = tail.left + tail.width / 2 - box.left;
        if (Math.abs(tip - tailXs[index]!) > 1) problems.push(`${index}: しっぽの先 ${tip}`);
        // 「ほか N 件」が付く場合も確かめる (ひとことは 1 行になる)
        li.setAttribute('data-others', '');
        const body = li.querySelector<HTMLElement>('.crew-body')!;
        if (!body.querySelector('.crew-others')) {
          const others = document.createElement('p');
          others.className = 'crew-others';
          others.textContent = 'ほか2件';
          body.append(others);
        }
        const text = li.querySelector('.crew-text')!.getBoundingClientRect();
        const last = body.lastElementChild!.getBoundingClientRect();
        if (last.bottom > box.bottom) problems.push(`${index}: ほか付きで枠の外`);
        if (text.bottom > box.bottom) problems.push(`${index}: ひとことが枠の外`);
        if (body.scrollHeight > body.clientHeight) problems.push(`${index}: 中身が切れる`);
      });
      return problems;
    }, tails);
    expect(result).toEqual([]);
  });

  // 番号 (1〜6) は layout.json の badge の位置にあり、係名・状態・ひとことの文字に重ならない。読み上げには出ない
  test('番号は badge の位置に 1〜6 の順で出て、文字に重ならず、読み上げに出ない', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
    const badges = Object.values(layout.people).map(({ bubble }) => bubble.badge);
    const result = await page.evaluate((expected) => {
      const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
      const problems: string[] = [];
      const numbers: string[] = [];
      [...document.querySelectorAll<HTMLElement>('.crew-bubble')].forEach((li, index) => {
        const step = li.querySelector<HTMLElement>('.crew-step')!;
        numbers.push(step.textContent ?? '');
        if (step.getAttribute('aria-hidden') !== 'true')
          problems.push(`${index}: aria-hidden が無い`);
        const r = step.getBoundingClientRect();
        const [x, y, w, h] = expected[index]!;
        const got = [r.left - scene.left, r.top - scene.top, r.width, r.height];
        // 枠の太さ (rem) は描くとき整数 px に丸まるので、0.5px までのずれは許す
        const want = [x, y, w, h];
        if (got.some((value, i) => Math.abs(value - want[i]!) > 0.5))
          problems.push(`${index}: 位置 ${got.join()}`);
        // 文字 (係名・状態・ひとこと) の行ごとの枠と重ならない
        for (const selector of ['.crew-name', '.state-chip', '.crew-text']) {
          for (const node of li.querySelectorAll(selector)) {
            const range = document.createRange();
            range.selectNodeContents(node);
            for (const t of range.getClientRects()) {
              const hit =
                t.left < r.right && t.right > r.left && t.top < r.bottom && t.bottom > r.top;
              if (hit && t.width > 0) problems.push(`${index}: ${selector} と重なる`);
            }
          }
        }
      });
      return { problems, numbers };
    }, badges);
    expect(result.numbers).toEqual(['1', '2', '3', '4', '5', '6']);
    expect(result.problems).toEqual([]);
  });

  // どの幅でも (字の token は流動なので、部屋の中は固定の token にしてある)、状態のチップはアイコンと文字の両方があり、
  // 係名と同じ行にあり、チップ・ひとことの最後の行が、はみ出しを切る .crew-body の枠に収まる
  for (const width of [1280, 1366, 1920, 2560]) {
    test(`幅 ${width}px: 状態のチップは係名と同じ行で、中身は切れない`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1000 });
      await page.goto('/');
      await expect(page.locator('img.room-back')).toBeVisible();
      const problems = await page.evaluate(() => {
        const found: string[] = [];
        const items = [...document.querySelectorAll<HTMLElement>('.crew-bubble')];
        if (items.length !== 6) found.push('吹き出しが 6 つではない');
        items.forEach((li, index) => {
          const chip = li.querySelector<HTMLElement>('.state-chip')!;
          const icon = chip.querySelector('.state-chip-icon')!.getBoundingClientRect();
          const name = li.querySelector('.crew-name')!.getBoundingClientRect();
          const body = li.querySelector<HTMLElement>('.crew-body')!.getBoundingClientRect();
          const box = li.getBoundingClientRect();
          const c = chip.getBoundingClientRect();
          const text = li.querySelector('.crew-text')!;
          const range = document.createRange();
          range.selectNodeContents(text);
          const lines = [...range.getClientRects()];
          const last = Math.max(...lines.map((r) => r.bottom), 0);
          if (icon.width === 0 || icon.height === 0) found.push(`${index}: アイコンが出ない`);
          if (!chip.textContent?.trim()) found.push(`${index}: 文字が無い`);
          if (c.top < name.top - 4 || c.top >= name.bottom) found.push(`${index}: 係名と別の行`);
          if (c.bottom > body.bottom) found.push(`${index}: チップが枠の外`);
          if (c.right > body.right + 0.5) found.push(`${index}: チップが右にはみ出す`);
          if (icon.left < c.left - 0.5 || icon.right > c.right + 0.5)
            found.push(`${index}: アイコンがチップの外`);
          const step = li.querySelector<HTMLElement>('.crew-step')!;
          const digit = document.createRange();
          digit.selectNodeContents(step);
          const d = digit.getBoundingClientRect();
          const s = step.getBoundingClientRect();
          if (d.width > s.width + 0.5 || d.height > s.height + 0.5)
            found.push(`${index}: 番号の字が札に収まらない`);
          if (last > body.bottom + 0.5) found.push(`${index}: ひとことの最後の行が切れる`);
          if (li.querySelector('.crew-body')!.scrollHeight > body.height + 0.5)
            found.push(`${index}: 中身が切れる`);
          if (box.width !== 231 || box.height !== 80) found.push(`${index}: 吹き出しの大きさ`);
        });
        return found;
      });
      expect(problems).toEqual([]);
    });
  }

  // 座った姿の 2 コマはその場で切り替わる (位置は動かない。動くと手前の層とずれる)
  test('タイピングは 2 コマをその場で切り替え、人は動かない', async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.goto('/');
    const typing = page.locator('.room-sprite[data-typing]').first();
    await expect(typing).toBeAttached();
    const frames = await typing.evaluate(async (el) => {
      const seen = new Set<string>();
      const boxes = new Set<string>();
      const end = performance.now() + 1500;
      while (performance.now() < end) {
        seen.add(getComputedStyle(el).objectPosition);
        const r = el.getBoundingClientRect();
        boxes.add(`${r.left},${r.top}`);
        await new Promise((resolve) => requestAnimationFrame(resolve));
      }
      return { positions: [...seen], boxes: boxes.size };
    });
    expect(frames.positions).toHaveLength(2);
    expect(frames.boxes).toBe(1);
  });
});

// 紙の札は room-layout.ts の paperTag.maxWidth (60px) の予算に収まり、キャラ・パソコン・「!」・部屋の外に掛からない。
// 札の幅は max-inline-size で切られた値ではなく、切らない自然な幅で測る (切られた値は予算を超えられないので、
// 測っても何も確かめられない)。5 桁の受付番号 (小さい字) でも、いちばん幅の広い数字でも
test.describe('paper tags @contract', () => {
  const settle = async (page: import('@playwright/test').Page) => {
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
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
    test(`${text} の札は、部屋の中に収まり、キャラ・パソコン・吹き出し・矢印・「!」に掛からない`, async ({
      page,
    }) => {
      await settle(page);
      // layout.json の、パソコン・人の枠・吹き出し (番号の札を含む)・机の継ぎ目の矢印
      const pcs = [
        ...Object.values(layout.people).flatMap(({ pc, sprite_frame, bubble }) => [
          pc.box,
          sprite_frame,
          bubble.box,
        ]),
        ...layout.flow_arrows.map(({ box }) => box),
      ];
      const problems = await page.evaluate(
        ({ label, pcs }) => {
          const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
          const obstacles = [
            ...[...document.querySelectorAll('.room-sprite, .room-alert')].map((el) =>
              el.getBoundingClientRect(),
            ),
            ...pcs.map(([x, y, w, h]) =>
              DOMRect.fromRect({ x: scene.left + x!, y: scene.top + y!, width: w!, height: h! }),
            ),
          ];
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
              if (overlap) found.push(`${desk}: キャラかパソコンか「!」に掛かる`);
            }
          }
          return [tags.length > 0 ? '' : '札が無い', ...found].filter(Boolean);
        },
        { label: text, pcs },
      );
      expect(problems).toEqual([]);
    });
  }

  test('課長の机の先頭の紙は、layout.json の paper_spot にあり、札は紙の右端にそろって左へ伸びる', async ({
    page,
  }) => {
    await settle(page);
    const manager = page.locator('.room-paper[data-desk="manager"]').first();
    await expect(manager).toBeAttached();
    const { image, tag } = await manager.evaluate((paper) => {
      const scene = document.querySelector('.office-room-scene')!.getBoundingClientRect();
      const img = paper.querySelector('.room-paper-image')!.getBoundingClientRect();
      const label = paper.querySelector('.room-paper-tag')!.getBoundingClientRect();
      return {
        image: { left: img.left - scene.left, right: img.right - scene.left },
        tag: label.right - scene.left,
      };
    });
    expect(image.left).toBe(layout.people.manager.paper_spot[0]);
    expect(image.right - image.left).toBe(24);
    expect(tag).toBe(image.right);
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
    await expect(page.locator('img.room-back')).toBeVisible();
    expect(await top(page, /^確認待ち/)).toBeGreaterThanOrEqual(await top(page, 'オフィス'));

    await fitOfficeWidth(page, 771);
    await expect(page.locator('img.room-back')).toBeHidden();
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

// 確認待ちは部屋の右 (部屋と同じ高さ)、活動ログは部屋と右の列の下の全幅 (約 6 行の高さ)。行が増えてもページを伸ばさず、一覧の中でスクロールする。
// 架空データ版の行は少ないので、既存の行を複製して増やす (見た目 = CSS だけを確かめる)
test.describe('office side panels @contract', () => {
  async function fillPanels(page: import('@playwright/test').Page) {
    const review = page.getByRole('list', { name: '確認待ちの一覧' });
    const log = page.getByRole('list', { name: '活動ログの一覧' });
    await expect(review).toBeVisible();
    await expect(log).toBeVisible();
    await page.evaluate(() => {
      for (const name of ['確認待ちの一覧', '活動ログの一覧']) {
        const list = document.querySelector(`[aria-label="${name}"]`)!;
        const first = list.firstElementChild!;
        for (let i = 0; i < 40; i += 1) list.append(first.cloneNode(true));
      }
    });
    return { review, log };
  }

  test('部屋の横に並ぶ幅 (1440px) では、確認待ちは部屋と同じ高さで、活動ログは下の全幅で 1 行ずつ並ぶ', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');
    await expect(page.locator('img.room-back')).toBeVisible();
    const rem = await page.evaluate(() =>
      parseFloat(getComputedStyle(document.documentElement).fontSize),
    );
    // 通常の長さの文は、1 行に収まる (行の高さが、文の 1 行の高さの 1.6 倍未満)
    const rows = await page.evaluate(() => {
      const row = document.querySelector('.activity-log-item')!.getBoundingClientRect().height;
      const message = document.querySelector('.activity-log-message')!;
      const lineHeight = parseFloat(getComputedStyle(message).lineHeight);
      return { row, lineHeight };
    });
    expect(rows.row).toBeLessThan(rows.lineHeight * 1.6);
    // はじめの行は上限より少ないので、上限に届くまで増やしてから、ページの高さを測る
    const heightBefore = await page.evaluate(() => {
      const list = document.querySelector('[aria-label="活動ログの一覧"]')!;
      for (let i = 0; i < 10; i += 1) list.append(list.firstElementChild!.cloneNode(true));
      return document.documentElement.scrollHeight;
    });
    const { review, log } = await fillPanels(page);
    const room = await page.locator('.office-page-room').boundingBox();
    const main = await page.locator('.office-page-main').boundingBox();
    const side = await page.locator('.office-page-side').boundingBox();
    const panel = await page.locator('.review-queue-panel').boundingBox();
    const logPanel = await page.locator('.activity-log-panel').boundingBox();
    expect(room).not.toBeNull();
    expect(side).not.toBeNull();
    expect(side!.height).toBeGreaterThan(0);
    expect(panel!.y + panel!.height).toBeLessThanOrEqual(room!.y + room!.height + 1);
    expect(panel!.height).toBeGreaterThan(room!.height - 2);
    // 活動ログは部屋の下で、部屋と右の列を合わせた幅いっぱい
    expect(logPanel!.y).toBeGreaterThanOrEqual(room!.y + room!.height);
    expect(Math.abs(logPanel!.x - main!.x)).toBeLessThanOrEqual(1);
    expect(Math.abs(logPanel!.width - main!.width)).toBeLessThanOrEqual(1);
    // 行が増えても、ページは伸びない (活動ログの一覧は、はじめから上限の高さ)
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(
      heightBefore + 1,
    );
    const logBox = await log.boundingBox();
    expect(logBox!.height).toBeLessThanOrEqual(11 * rem + 1);
    for (const list of [review, log]) {
      const { scrollHeight, clientHeight } = await list.evaluate((el) => ({
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
      }));
      expect(scrollHeight).toBeGreaterThan(clientHeight);
    }
    // 「確認を始める」は一覧がどれだけ長くても、画面に見える位置にある
    await expect(page.getByRole('link', { name: '確認を始める' })).toBeInViewport();
  });

  test('確認待ちが少ないとき、確認待ちの一覧はスクロールしない', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');
    const review = page.getByRole('list', { name: '確認待ちの一覧' });
    await expect(review).toBeVisible();
    expect(await review.evaluate((el) => el.scrollHeight <= el.clientHeight)).toBe(true);
  });

  // 文字 (root) を 20px にすると、横に並べる幅 (772px + 15rem + 3rem) は 1132px になる。
  // 旧しきい値 (px) の不具合の幅 (AIオフィスの幅 1060〜1100px) は折り返し (flex)、1132px 以上は grid。
  // AIオフィスの幅は、画面の幅 - 356px (サイドナビ 15rem = 300px + 余白 2 × 28px)。測った値でも確かめる
  for (const [container, layout] of [
    [1080, 'wrapped'],
    [1100, 'wrapped'],
    [1140, 'grid'],
    [1200, 'grid'],
  ] as const) {
    test(`文字 20px・AIオフィスの幅 ${container}px (${layout}) でも、右の列は高さがあり、部屋の下の行に重ならない`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: container + 356, height: 900 });
      await page.addInitScript(() => {
        document.addEventListener('DOMContentLoaded', () => {
          document.documentElement.style.fontSize = '20px';
        });
      });
      await page.goto('/');
      await expect(page.locator('.office-page-room')).toBeVisible();
      const { review, log } = await fillPanels(page);
      const measured = await page.locator('.office-page').boundingBox();
      expect(Math.abs(measured!.width - container)).toBeLessThanOrEqual(2);
      const isGrid = await page
        .locator('.office-page-main')
        .evaluate((el) => getComputedStyle(el).display === 'grid');
      expect(isGrid).toBe(layout === 'grid');
      const main = await page.locator('.office-page-main').boundingBox();
      const room = await page.locator('.office-page-room').boundingBox();
      const side = await page.locator('.office-page-side').boundingBox();
      expect(main).not.toBeNull();
      expect(side!.height).toBeGreaterThan(0);
      expect(side!.y + side!.height).toBeLessThanOrEqual(main!.y + main!.height + 1);
      if (layout === 'grid') {
        expect(side!.y + side!.height).toBeLessThanOrEqual(room!.y + room!.height + 1);
      }
      const logPanel = await page.locator('.activity-log-panel').boundingBox();
      expect(logPanel!.y).toBeGreaterThanOrEqual(main!.y + main!.height);
      const box = await review.boundingBox();
      expect(box!.y + box!.height).toBeLessThanOrEqual(main!.y + main!.height + 1);
      expect(await log.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
    });
  }

  // 大きな文字の grid: 確認待ちのパネルは部屋の高さに収まり、「確認を始める」が全部見え、一覧の最後の行までスクロールで届く。
  // 活動ログは下の全幅で、上限の高さ (11rem) までで、最後の行まで届く
  for (const [rootPx, viewport] of [
    [24, 1920],
    [28, 2560],
    [32, 2560],
  ] as const) {
    test(`文字 ${rootPx}px・画面 ${viewport}px (grid) でも、確認待ちは切れず、確認を始めるが全部見える`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: viewport, height: 1200 });
      await page.addInitScript((px) => {
        document.addEventListener('DOMContentLoaded', () => {
          document.documentElement.style.fontSize = `${px}px`;
        });
      }, rootPx);
      await page.goto('/');
      await expect(page.locator('.office-page-room')).toBeVisible();
      const { review, log } = await fillPanels(page);
      expect(
        await page
          .locator('.office-page-main')
          .evaluate((el) => getComputedStyle(el).display === 'grid'),
      ).toBe(true);
      const room = await page.locator('.office-page-room').boundingBox();
      const reviewPanel = await page.locator('.review-queue-panel').boundingBox();
      expect(reviewPanel!.y + reviewPanel!.height).toBeLessThanOrEqual(room!.y + room!.height + 1);
      const reviewBox = await review.boundingBox();
      expect(reviewBox!.height).toBeGreaterThan(0);
      const start = await page.getByRole('link', { name: '確認を始める' }).boundingBox();
      expect(start!.y + start!.height).toBeLessThanOrEqual(reviewPanel!.y + reviewPanel!.height);
      expect(start!.y).toBeGreaterThanOrEqual(reviewPanel!.y);
      expect(reviewBox!.y + reviewBox!.height).toBeLessThanOrEqual(start!.y);
      for (const list of [review, log]) {
        const reachable = await list.evaluate((el) => {
          el.scrollTop = el.scrollHeight;
          const last = el.lastElementChild!.getBoundingClientRect();
          const box = el.getBoundingClientRect();
          return last.bottom <= box.bottom + 0.5 && last.top >= box.top - 0.5;
        });
        expect(reachable).toBe(true);
      }
      const logPanel = await page.locator('.activity-log-panel').boundingBox();
      const logBox = await log.boundingBox();
      expect(logBox!.y + logBox!.height).toBeLessThanOrEqual(logPanel!.y + logPanel!.height + 0.5);
    });
  }

  test('折り返す幅 (1000px) では、一覧の高さが上限 (確認待ち 20rem・活動ログ 11rem) までで、スクロールする', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1000, height: 900 });
    await page.goto('/');
    const { review, log } = await fillPanels(page);
    const rem = await page.evaluate(() =>
      parseFloat(getComputedStyle(document.documentElement).fontSize),
    );
    for (const [list, cap] of [
      [review, 20],
      [log, 11],
    ] as const) {
      const box = await list.boundingBox();
      expect(box!.height).toBeLessThanOrEqual(cap * rem + 1);
      expect(await list.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
    }
  });

  test('スマホの幅 (390px) では、一覧の高さは上限 (確認待ち 20rem・活動ログ 11rem) までで、スクロールする', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    const { review, log } = await fillPanels(page);
    const rem = await page.evaluate(() =>
      parseFloat(getComputedStyle(document.documentElement).fontSize),
    );
    for (const [list, cap] of [
      [review, 20],
      [log, 11],
    ] as const) {
      const box = await list.boundingBox();
      expect(box!.height).toBeLessThanOrEqual(cap * rem + 1);
      expect(box!.height).toBeLessThanOrEqual(844 * 0.4 + 1);
      expect(await list.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
    }
  });

  test('一覧は Tab で届き、フォーカスの輪が見える', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');
    const { log } = await fillPanels(page);
    await log.focus();
    await page.keyboard.press('Shift+Tab');
    await page.keyboard.press('Tab');
    await expect(log).toBeFocused();
    expect(await log.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('solid');
  });
});

// 最終更新の時刻は後から出る。出たときに見出しが広がって、検索とボタンが 2 段目へ折り返し、
// 本文が下へ動いてはいけない (見えない場所取りで幅を先に取る)
test.describe('top bar @contract', () => {
  test('/master: 上部バーの高さは、時刻が出る前後で変わらず、CLS は 0.1 未満', async ({
    browser,
  }) => {
    for (let run = 0; run < 3; run += 1) {
      const context = await browser.newContext({ viewport: { width: 1366, height: 900 } });
      const page = await context.newPage();
      await page.addInitScript(() => {
        const w = window as unknown as { shifts: number; heights: number[] };
        w.shifts = 0;
        w.heights = [];
        new PerformanceObserver((list) => {
          for (const entry of list.getEntries() as unknown as {
            value: number;
            hadRecentInput: boolean;
          }[]) {
            if (!entry.hadRecentInput) w.shifts += entry.value;
          }
        }).observe({ type: 'layout-shift', buffered: true });
        const sample = () => {
          const bar = document.querySelector('.top-bar');
          if (bar) w.heights.push(bar.getBoundingClientRect().height);
          requestAnimationFrame(sample);
        };
        requestAnimationFrame(sample);
      });
      await page.goto('/master');
      await expect(page.locator('.top-bar time')).toBeVisible();
      await page.waitForTimeout(500);
      const result = await page.evaluate(() => {
        const w = window as unknown as { shifts: number; heights: number[] };
        return { shifts: w.shifts, heights: [...new Set(w.heights.map((h) => Math.round(h)))] };
      });
      expect(result.heights).toHaveLength(1);
      expect(result.shifts).toBeLessThan(0.1);
      await context.close();
    }
  });
});
