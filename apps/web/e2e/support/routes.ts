/** E2E で回す、アプリの全ルート (注文の確認は架空データ版の注文 ID で開く)。 */
export const appRoutes = [
  '/',
  '/reviews',
  '/orders',
  '/orders/fixture-order-1/review',
  '/master',
  '/settings',
  '/login',
] as const;
