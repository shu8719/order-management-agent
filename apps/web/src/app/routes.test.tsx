import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../test/render-app';

describe('ルーター', () => {
  it.each([
    ['/', 'AIオフィス'],
    ['/reviews', '確認待ち'],
    ['/orders', '注文一覧'],
    ['/orders/order-1/review', '注文の確認'],
    ['/master', '品番マスタ・在庫'],
    ['/settings', '設定'],
  ])('%s を開くと、画面名「%s」の見出しが出る', async (path, title) => {
    renderApp({ path });
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument();
  });

  it('/login を開くと、ログイン画面が出る', async () => {
    renderApp({ path: '/login' });
    expect(await screen.findByRole('heading', { level: 1, name: 'ログイン' })).toBeInTheDocument();
  });

  it('存在しない URL を開くと、AIオフィス (/) へ戻る', async () => {
    const { router } = renderApp({ path: '/no-such-page' });
    expect(
      await screen.findByRole('heading', { level: 1, name: 'AIオフィス' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/');
  });
});

describe('左のナビゲーション', () => {
  it('5 つの画面へのリンクが ui-spec の表記で並ぶ', async () => {
    renderApp();
    const nav = await screen.findByRole('navigation', { name: 'メイン' });
    expect(
      within(nav)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['AIオフィス', '確認待ち', '注文一覧', '品番マスタ・在庫', '設定']);
  });

  it.each([
    ['/', 'AIオフィス'],
    ['/reviews', '確認待ち'],
    ['/orders', '注文一覧'],
    ['/orders/order-1/review', '注文一覧'],
    ['/master', '品番マスタ・在庫'],
    ['/settings', '設定'],
  ])('%s では「%s」のリンクにだけ aria-current="page" が付く', async (path, current) => {
    renderApp({ path });
    const nav = await screen.findByRole('navigation', { name: 'メイン' });
    const marked = within(nav)
      .getAllByRole('link')
      .filter((link) => link.getAttribute('aria-current') === 'page');
    expect(marked.map((link) => link.textContent)).toEqual([current]);
  });

  it('リンクを選ぶと、その画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderApp();
    const nav = await screen.findByRole('navigation', { name: 'メイン' });
    await user.click(within(nav).getByRole('link', { name: '注文一覧' }));
    expect(await screen.findByRole('heading', { level: 1, name: '注文一覧' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/orders');
  });
});
