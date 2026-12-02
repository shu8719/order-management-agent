import { useRef, ViewTransition } from 'react';
import { Outlet, useLocation, useMatches } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import { useOrderSummaries } from '../shared/data/use-subscriptions';
import { latestUpdatedAt } from '../shared/domain/order-summary';
import { isAwaitingReview } from '../shared/domain/review-queue';
import { screenTitle } from '../shared/routing/screen-handle';
import './AppShell.css';
import { SideNav } from './SideNav';
import { ThemeControl } from './ThemeControl';
import { TopBar } from './TopBar';
import { UploadDialog } from './UploadDialog';

/** ログイン以外の画面に共通の枠 (左のナビゲーションと上部の帯)。 */
export function AppShell() {
  const user = useDataSource().getCurrentUser();
  const summaries = useOrderSummaries();
  const lastUpdated = latestUpdatedAt(summaries);
  const reviewCount = summaries.filter(isAwaitingReview).length;
  const uploadRef = useRef<HTMLDialogElement>(null);
  // 注文書のアップロードは approver・admin だけ (viewer には出さない)
  const canUpload = user.role !== 'viewer';
  const title = screenTitle(useMatches()) ?? '';
  const { pathname } = useLocation();

  return (
    <div className="app-shell">
      <a className="app-shell-skip-link" href="#main">
        本文へ移動
      </a>
      <div className="app-shell-layout">
        <SideNav user={user} reviewCount={reviewCount} footer={<ThemeControl />} />
        <div className="app-shell-content">
          <TopBar
            title={title}
            tenantName={user.tenantName}
            lastUpdated={lastUpdated}
            onUpload={canUpload ? () => uploadRef.current?.showModal() : null}
          />
          <main id="main" className="app-shell-main" tabIndex={-1}>
            {/* 画面が変わると key が変わり、古い本文と新しい本文を View Transitions でつなぐ。
                同じ画面の中の更新 (絞り込みなど) では、画面全体の切り替えをしない (update="none") */}
            <ViewTransition key={pathname} default="screen-change" update="none">
              <div className="app-shell-screen">
                <Outlet />
              </div>
            </ViewTransition>
          </main>
        </div>
      </div>
      {canUpload && <UploadDialog ref={uploadRef} onClose={() => uploadRef.current?.close()} />}
    </div>
  );
}
