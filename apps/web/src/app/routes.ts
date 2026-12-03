import { redirect, type RouteObject } from 'react-router';
import { LoginPage } from './login/LoginPage';
import { MasterPage } from './master/MasterPage';
import { OfficePage } from './office/OfficePage';
import { OrderReviewPage } from './order-review/OrderReviewPage';
import { OrdersPage } from './orders/OrdersPage';
import { ReviewsPage } from './reviews/ReviewsPage';
import { SettingsPage } from './settings/SettingsPage';
import type { ScreenHandle } from './shared/routing/screen-handle';
import { RedirectAfterLogin, RedirectToLogin } from './shared/routing/auth-redirects';
import { AppShell } from './shell/AppShell';

function screen(title: string): ScreenHandle {
  return { title };
}

/** 画面ごとの URL。ログイン以外は共通の枠 (AppShell) の中に出す。 */
export const routes: RouteObject[] = [
  {
    Component: AppShell,
    children: [
      { index: true, Component: OfficePage, handle: screen('AIオフィス') },
      { path: 'reviews', Component: ReviewsPage, handle: screen('確認待ち') },
      { path: 'orders', Component: OrdersPage, handle: screen('注文一覧') },
      { path: 'orders/:id/review', Component: OrderReviewPage, handle: screen('注文の確認') },
      { path: 'master', Component: MasterPage, handle: screen('品番マスタ・在庫') },
      { path: 'settings', Component: SettingsPage, handle: screen('設定') },
    ],
  },
  { path: 'login', Component: LoginPage },
  // 存在しない URL は AIオフィスへ戻す (履歴は置き換える)
  { path: '*', loader: () => redirect('/') },
];

/** 本物版でログインしていないとき。どの URL もログイン画面へ移し、開こうとしていた URL を next に持つ */
export const signedOutRoutes: RouteObject[] = [
  { path: 'login', Component: LoginPage },
  { path: '*', Component: RedirectToLogin },
];

/** 本物版でログインしているとき。ログイン画面は、next (無ければ AIオフィス) へ移す */
export const signedInRoutes: RouteObject[] = routes.map((route) =>
  route.path === 'login' ? { path: 'login', Component: RedirectAfterLogin } : route,
);
