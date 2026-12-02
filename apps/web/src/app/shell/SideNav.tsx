import { Building, Inbox, ListOrdered, Package, Settings, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { NavLink } from 'react-router';
import type { CurrentUser, Role } from '../shared/data/data-source';
import './SideNav.css';

interface NavItem {
  readonly to: string;
  readonly label: string;
  readonly Icon: LucideIcon;
  /** true なら、その URL ちょうどのときだけ今いる画面にする (/ が全画面に一致しないように) */
  readonly end?: boolean;
}

const items: readonly NavItem[] = [
  { to: '/', label: 'AIオフィス', Icon: Building, end: true },
  { to: '/reviews', label: '確認待ち', Icon: Inbox },
  // /orders/:id/review でも「注文一覧」を今いる画面にする
  { to: '/orders', label: '注文一覧', Icon: ListOrdered },
  { to: '/master', label: '品番マスタ・在庫', Icon: Package },
  { to: '/settings', label: '設定', Icon: Settings },
];

const roleLabels: Record<Role, string> = {
  admin: '管理者',
  approver: '受注担当',
  viewer: '閲覧者',
};

interface SideNavProps {
  user: CurrentUser;
  /** 確認待ち (needs_review と awaiting_approval) の件数。ナビの「確認待ち」のバッジに出す */
  reviewCount: number;
  footer: ReactNode;
}

export function SideNav({ user, reviewCount, footer }: SideNavProps) {
  return (
    <div className="side-nav">
      <div className="side-nav-inner">
        <p className="side-nav-brand">受発注AI</p>
        <nav aria-label="メイン">
          <ul className="side-nav-list">
            {items.map(({ to, label, Icon, end }) => (
              <li key={to}>
                <NavLink className="side-nav-link" to={to} end={end}>
                  <Icon className="side-nav-icon" />
                  <span>{label}</span>
                  {to === '/reviews' && reviewCount > 0 && (
                    <>
                      {' '}
                      <span className="side-nav-badge">
                        {reviewCount}
                        <span className="visually-hidden">件</span>
                      </span>
                    </>
                  )}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <div className="side-nav-footer">
          <section className="side-nav-user" aria-label="ログイン中の利用者">
            <p className="side-nav-user-name">{user.displayName}</p>
            <p className="side-nav-user-role">{roleLabels[user.role]}</p>
          </section>
          {footer}
        </div>
      </div>
    </div>
  );
}
