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
