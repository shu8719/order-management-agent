import { expect, test } from '@playwright/test';

// 画面にはクレジットを出さないが、pixel-agents の MIT の許諾文はアプリと一緒に配る
test('/licenses/pixel-agents.txt が配信され、著作権表示と MIT の許諾文を含む', async ({
  request,
}) => {
  const response = await request.get('/licenses/pixel-agents.txt');
  expect(response.ok()).toBe(true);
  const text = await response.text();
  expect(text).toContain('Pablo De Lucca');
  expect(text).toContain('MIT');
  expect(text).toContain('Permission is hereby granted');
  expect(text).toContain('The above copyright notice and this permission notice shall be included');
});
