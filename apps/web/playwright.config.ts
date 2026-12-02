import { defineConfig, devices } from '@playwright/test';

// E2E は人間の dev server (pnpm start の 4200) と重ならない 4320 で、本番ビルドの preview を開く。
// admin にだけ出る操作 (品番マスタ・在庫の登録と取り込み、設定の変更) は、架空データ版の役割を
// admin にしたビルドを 4321 で開いて確かめる (e2e/support/routes.ts の adminBaseURL)。
// 同じプロジェクトの preview を 2 つ開くので、2 つ目は --bypass-lock で Vite のプロセスの重複検出を外す。
// PLAYWRIGHT_TEST_BASE_URL を渡すと、その URL を相手にして webServer を起動しない。
const baseURL = process.env['PLAYWRIGHT_TEST_BASE_URL'] ?? 'http://localhost:4320';
const adminBaseURL = 'http://localhost:4321';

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
    : [
        {
          command: 'pnpm exec vite build && pnpm exec vite preview --port 4320 --strictPort',
          url: baseURL,
          reuseExistingServer: false,
          timeout: 120_000,
        },
        {
          command:
            'VITE_FIXTURE_ROLE=admin pnpm exec vite build --outDir dist-admin && pnpm exec vite preview --outDir dist-admin --port 4321 --strictPort --bypass-lock',
          url: adminBaseURL,
          reuseExistingServer: false,
          timeout: 120_000,
        },
      ],
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
