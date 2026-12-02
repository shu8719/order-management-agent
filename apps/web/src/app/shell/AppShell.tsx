import { ViewTransition } from 'react';
import { Outlet, useLocation, useMatches } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import { useOrderSummaries } from '../shared/data/use-order-summaries';
import { latestUpdatedAt } from '../shared/domain/order-summary';
import { screenTitle } from '../shared/routing/screen-handle';
import './AppShell.css';
import { SideNav } from './SideNav';
import { ThemeControl } from './ThemeControl';
import { TopBar } from './TopBar';

/** ログイン以外の画面に共通の枠 (左のナビゲーションと上部の帯)。 */
export function AppShell() {
  const user = useDataSource().getCurrentUser();
  const lastUpdated = latestUpdatedAt(useOrderSummaries());
  const title = screenTitle(useMatches()) ?? '';
  const { pathname } = useLocation();

  return (
    <div className="app-shell">
      <a className="app-shell-skip-link" href="#main">
        本文へ移動
      </a>
      <div className="app-shell-layout">
        <SideNav user={user} footer={<ThemeControl />} />
        <div className="app-shell-content">
          <TopBar title={title} tenantName={user.tenantName} lastUpdated={lastUpdated} />
          <main id="main" className="app-shell-main" tabIndex={-1}>
            {/* 画面が変わると key が変わり、古い本文と新しい本文を View Transitions でつなぐ */}
            <ViewTransition key={pathname} default="screen-change">
              <div className="app-shell-screen">
                <Outlet />
              </div>
            </ViewTransition>
          </main>
        </div>
      </div>
    </div>
  );
}
