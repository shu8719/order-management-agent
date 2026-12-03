import { parseOrderListQuery, toSearchParams } from './order-list-query';

describe('注文一覧の状態を URL の検索パラメータで持つ', () => {
  it('何も無ければ、すべて・新しい順・1 ページ目', () => {
    expect(parseOrderListQuery(new URLSearchParams())).toEqual({
      tab: 'all',
      q: '',
      from: '',
      to: '',
      sort: 'newest',
      page: 1,
    });
  });

  it('タブ・検索・期間・並び順・ページを読む', () => {
    const params = new URLSearchParams(
      'tab=review&q=東山&from=2026-12-01&to=2026-12-02&sort=oldest&page=2',
    );
    expect(parseOrderListQuery(params)).toEqual({
      tab: 'review',
      q: '東山',
      from: '2026-12-01',
      to: '2026-12-02',
      sort: 'oldest',
      page: 2,
    });
  });

  it('知らない値は既定に戻す', () => {
    const params = new URLSearchParams('tab=unknown&sort=random&page=-3&from=yesterday');
    expect(parseOrderListQuery(params)).toMatchObject({
      tab: 'all',
      sort: 'newest',
      page: 1,
      from: '',
    });
  });

  it('既定の値は URL に書かない', () => {
    expect(
      toSearchParams({ tab: 'all', q: '', from: '', to: '', sort: 'newest', page: 1 }).toString(),
    ).toBe('');
    expect(
      toSearchParams({
        tab: 'failed',
        q: '#1042',
        from: '',
        to: '',
        sort: 'newest',
        page: 3,
      }).toString(),
    ).toBe('tab=failed&q=%231042&page=3');
  });
});
