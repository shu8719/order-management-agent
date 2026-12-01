import { defineConfig, devices } from '@playwright/test';

// E2E は人間の dev server (pnpm start の 4200) と重ならない 4320 で、本番ビルドの preview を開く。
// PLAYWRIGHT_TEST_BASE_URL を渡すと、その URL を相手にして webServer を起動しない。
const baseURL = process.env['PLAYWRIGHT_TEST_BASE_URL'] ?? 'http://localhost:4320';

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  fullyParallel: true,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL,
    trace: 'on-first-retry',
  },
  webServer: process.env['PLAYWRIGHT_TEST_BASE_URL']
    ? undefined
    : {
        command: 'pnpm exec vite build && pnpm exec vite preview --port 4320 --strictPort',
        url: baseURL,
        reuseExistingServer: false,
        timeout: 120_000,
      },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
