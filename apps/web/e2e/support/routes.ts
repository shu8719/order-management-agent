/** E2E で回す、アプリの全ルート (注文の確認は、照合で止まった架空データ版の注文で開く)。 */
export const appRoutes = [
  '/',
  '/reviews',
  '/orders',
  '/orders/fixture-order-1042/review',
  '/master',
  '/settings',
  '/login',
] as const;

/**
 * 架空データ版の役割を admin にしたビルド (playwright.config.ts の 2 つ目の webServer)。
 * PLAYWRIGHT_TEST_BASE_URL で外の URL を相手にするときは、admin のビルドが無いので確かめない。
 */
export const adminBaseURL = process.env['PLAYWRIGHT_TEST_BASE_URL']
  ? null
  : 'http://localhost:4321';

/** admin にだけ操作が出る画面 */
export const adminRoutes = ['/master', '/settings'] as const;
