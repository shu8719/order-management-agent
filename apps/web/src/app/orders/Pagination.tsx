import type { OrderListQuery } from '../shared/data/data-source';
import { Link } from 'react-router';
import { queryHref } from './order-list-query';

interface PaginationProps {
  query: OrderListQuery;
  total: number;
  pageSize: number;
}

/** ページ送り。1 ページに収まるときは出さない。 */
export function Pagination({ query, total, pageSize }: PaginationProps) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <nav className="pagination" aria-label="ページ">
      {query.page > 1 && (
        <Link
          className="button button-secondary"
          to={queryHref({ ...query, page: query.page - 1 })}
        >
          前のページ
        </Link>
      )}
      <span className="pagination-status">
        {query.page} / {pages} ページ
      </span>
      {query.page < pages && (
        <Link
          className="button button-secondary"
          to={queryHref({ ...query, page: query.page + 1 })}
        >
          次のページ
        </Link>
      )}
    </nav>
  );
}
