import type { OrderListQuery, OrderSort } from '../shared/data/data-source';
import { isOrderTab } from '../shared/domain/order-tabs';

// 注文一覧の状態 (絞り込み・検索・期間・並び順・ページ) は URL の検索パラメータに持ち、
// 再読み込みしても、リンクを共有しても同じ一覧が開くようにする。

const defaults: OrderListQuery = { tab: 'all', q: '', from: '', to: '', sort: 'newest', page: 1 };

const datePattern = /^\d{4}-\d{2}-\d{2}$/;

function date(value: string | null): string {
  return value !== null && datePattern.test(value) ? value : '';
}

function sort(value: string | null): OrderSort {
  return value === 'oldest' ? 'oldest' : 'newest';
}

function page(value: string | null): number {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 ? n : 1;
}

export function parseOrderListQuery(params: URLSearchParams): OrderListQuery {
  const tab = params.get('tab');
  return {
    tab: isOrderTab(tab) ? tab : 'all',
    q: params.get('q') ?? '',
    from: date(params.get('from')),
    to: date(params.get('to')),
    sort: sort(params.get('sort')),
    page: page(params.get('page')),
  };
}

/** 既定と違う値だけを URL に書く。 */
export function toSearchParams(query: OrderListQuery): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of ['tab', 'q', 'from', 'to', 'sort', 'page'] as const) {
    if (query[key] !== defaults[key]) params.set(key, String(query[key]));
  }
  return params;
}

/** 一覧の状態を表すリンクの行き先 (例: ?tab=failed)。既定の状態は ? */
export function queryHref(query: OrderListQuery): string {
  const search = toSearchParams(query).toString();
  return search === '' ? '?' : `?${search}`;
}
