import { useId, useState, type SubmitEvent } from 'react';
import type { OrderListQuery, OrderSort } from '../shared/data/data-source';
import { orderTabs, type OrderTab } from '../shared/domain/order-tabs';
import { Link } from 'react-router';
import { queryHref } from './order-list-query';
import './OrderFilters.css';

const tabLabels: Record<OrderTab, string> = {
  all: 'すべて',
  processing: '処理中',
  review: '確認待ち',
  confirmed: '確定',
  rejected: '差し戻し',
  failed: '失敗',
};

interface OrderFiltersProps {
  query: OrderListQuery;
  /** タブごとの件数 (読み込む前は null) */
  counts: Readonly<Record<OrderTab, number>> | null;
  onChange: (query: OrderListQuery) => void;
}

interface SearchFields {
  readonly q: string;
  readonly from: string;
  readonly to: string;
}

// 検索と期間のフォーム。URL が変わったら (親が key で) 作り直し、URL の値から始める
function OrderSearch({
  initial,
  onSearch,
}: {
  initial: SearchFields;
  onSearch: (fields: SearchFields) => void;
}) {
  const [fields, setFields] = useState(initial);
  const ids = { q: useId(), from: useId(), to: useId() };
  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    onSearch(fields);
  }
  return (
    <form
      className="order-search order-search-form"
      role="search"
      aria-label="注文を探す"
      onSubmit={handleSubmit}
    >
      <div className="order-search-field order-search-text">
        <label htmlFor={ids.q}>注文番号・取引先・品名</label>
        <input
          id={ids.q}
          className="input"
          type="search"
          value={fields.q}
          onChange={(event) => setFields({ ...fields, q: event.currentTarget.value })}
        />
      </div>
      <div className="order-search-field">
        <label htmlFor={ids.from}>受信日（から）</label>
        <input
          id={ids.from}
          className="input"
          type="date"
          value={fields.from}
          max={fields.to || undefined}
          onChange={(event) => setFields({ ...fields, from: event.currentTarget.value })}
        />
      </div>
      <div className="order-search-field">
        <label htmlFor={ids.to}>受信日（まで）</label>
        <input
          id={ids.to}
          className="input"
          type="date"
          value={fields.to}
          min={fields.from || undefined}
          onChange={(event) => setFields({ ...fields, to: event.currentTarget.value })}
        />
      </div>
      <button type="submit" className="button button-secondary">
        探す
      </button>
    </form>
  );
}

/** 状態の絞り込みのタブ (件数付き)、検索と期間、並び順。どれも URL の検索パラメータに持つ。 */
export function OrderFilters({ query, counts, onChange }: OrderFiltersProps) {
  const sortId = useId();
  return (
    <div className="order-filters">
      <nav className="order-tabs" aria-label="状態で絞り込む">
        <ul className="order-tabs-list">
          {orderTabs.map((tab) => (
            <li key={tab}>
              <Link
                className="order-tab"
                to={queryHref({ ...query, tab, page: 1 })}
                aria-current={tab === query.tab ? 'page' : undefined}
              >
                {tabLabels[tab]}{' '}
                <span className="order-tab-count">{counts ? counts[tab] : '…'}</span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="order-filters-row">
        <OrderSearch
          key={`${query.q}|${query.from}|${query.to}`}
          initial={{ q: query.q, from: query.from, to: query.to }}
          onSearch={(fields) => onChange({ ...query, ...fields, page: 1 })}
        />
        <div className="order-sort">
          <label htmlFor={sortId}>並び順</label>
          <select
            id={sortId}
            className="input"
            value={query.sort}
            onChange={(event) =>
              onChange({ ...query, sort: event.currentTarget.value as OrderSort, page: 1 })
            }
          >
            <option value="newest">新しい順</option>
            <option value="oldest">古い順</option>
          </select>
        </div>
      </div>
    </div>
  );
}
