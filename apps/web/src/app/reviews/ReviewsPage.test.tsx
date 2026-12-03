import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import { ForbiddenError, type OrderSummary, type Role } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

const now = '2026-12-02T01:00:00Z';

const summaries: OrderSummary[] = [
  orderSummary({
    id: 'r1',
    receiptNo: 1042,
    customerName: '東山製作所',
    stage: 'matching',
    status: 'needs_review',
    reviewReason: '品番の候補が2件',
    updatedAt: '2026-12-02T00:48:00Z',
  }),
  orderSummary({
    id: 'r2',
    receiptNo: 1044,
    customerName: '中央機工',
    stage: 'allocation',
    status: 'needs_review',
    reviewReason: '在庫が足りません',
    updatedAt: '2026-12-02T00:30:00Z',
  }),
  orderSummary({
    id: 'a1',
    receiptNo: 1039,
    customerName: '北浜工業',
    stage: 'done',
    status: 'awaiting_approval',
    batchApprovable: true,
    lineCount: 2,
    version: 4,
    updatedAt: '2026-12-02T00:40:00Z',
  }),
  orderSummary({
    id: 'a2',
    receiptNo: 1038,
    customerName: '西川商店',
    stage: 'done',
    status: 'awaiting_approval',
    batchApprovable: true,
    version: 2,
    updatedAt: '2026-12-02T00:34:00Z',
  }),
  // 途中で止まって人が直した注文は、最終承認待ちでも問題なしではない
  orderSummary({
    id: 'a3',
    receiptNo: 1037,
    customerName: '南町金物',
    stage: 'done',
    status: 'awaiting_approval',
    batchApprovable: false,
    updatedAt: '2026-12-02T00:20:00Z',
  }),
  orderSummary({ id: 'p1', receiptNo: 1045, stage: 'intake', status: 'processing' }),
];

function renderReviews(role: Role = 'approver', orders = summaries) {
  const dataSource = createFixtureDataSource({ role, orderSummaries: orders });
  return { ...renderApp({ path: '/reviews', dataSource, now }), dataSource };
}

async function section(name: string) {
  return within(await screen.findByRole('region', { name }));
}

describe('確認待ち: 一覧', () => {
  it('途中で止まった注文 (理由付き) を、待ち時間の長い順に並べる', async () => {
    renderReviews();
    const stopped = await section('途中で止まった注文');
    const items = stopped.getAllByRole('listitem');
    expect(items.map((item) => within(item).getByRole('link').textContent)).toEqual([
      expect.stringContaining('#1044'),
      expect.stringContaining('#1042'),
    ]);
    expect(items[0]).toHaveTextContent('在庫が足りません');
    expect(items[0]).toHaveTextContent('30分');
  });

  it('最終承認待ちを分けて、待ち時間の長い順に並べる', async () => {
    renderReviews();
    const awaiting = await section('最終承認待ち');
    expect(
      awaiting.getAllByRole('listitem').map((item) => within(item).getByRole('link').textContent),
    ).toEqual([
      expect.stringContaining('#1037'),
      expect.stringContaining('#1038'),
      expect.stringContaining('#1039'),
    ]);
  });

  it('行を選ぶと、その注文の id で確認画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderReviews();
    const stopped = await section('途中で止まった注文');
    await user.click(stopped.getByRole('link', { name: /#1042/ }));
    expect(router.state.location.pathname).toBe('/orders/r1/review');
  });

  it('対象がないとき「確認待ちの注文はありません」を出す', async () => {
    renderReviews('approver', [summaries[5]!]);
    expect(await screen.findByText('確認待ちの注文はありません')).toBeInTheDocument();
  });

  it('ナビの「確認待ち」の件数バッジに needs_review と awaiting_approval の件数を出す', async () => {
    renderReviews();
    const nav = within(await screen.findByRole('navigation', { name: 'メイン' }));
    expect(nav.getByRole('link', { name: '確認待ち 5件' })).toBeInTheDocument();
  });
});

describe('確認待ち: まとめて承認', () => {
  it('問題なし (batchApprovable) の注文だけに選ぶチェックボックスが出る', async () => {
    renderReviews();
    const awaiting = await section('最終承認待ち');
    expect(awaiting.getAllByRole('checkbox').map((box) => box.getAttribute('aria-label'))).toEqual([
      '#1038 をまとめて承認に入れる',
      '#1039 をまとめて承認に入れる',
    ]);
    const stopped = await section('途中で止まった注文');
    expect(stopped.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('選ぶまでは「まとめて承認」を押せない', async () => {
    renderReviews();
    expect(await screen.findByRole('button', { name: 'まとめて承認' })).toBeDisabled();
  });

  it('ダイアログに注文ごとの明細の要約 (品番・品名・数量・回答納期) と原本の縮小画像を並べ、承認すると確定になる', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderReviews();
    const awaiting = await section('最終承認待ち');
    await user.click(awaiting.getByRole('checkbox', { name: '#1038 をまとめて承認に入れる' }));
    await user.click(awaiting.getByRole('checkbox', { name: '#1039 をまとめて承認に入れる' }));
    await user.click(screen.getByRole('button', { name: 'まとめて承認' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'まとめて承認（2件）' }));
    const orders = await dialog.findAllByRole('article');
    expect(orders).toHaveLength(2);
    const first = within(orders[0]!);
    expect(first.getByRole('heading', { name: /#1038/ })).toBeInTheDocument();
    expect(first.getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      '品番',
      '品名',
      '数量',
      '回答納期',
    ]);
    expect(within(orders[1]!).getAllByRole('row')).toHaveLength(3);
    expect(first.getByRole('button', { name: '#1038 の原本を拡大' })).toBeInTheDocument();
    await user.click(dialog.getByRole('button', { name: '2件を承認' }));
    expect(await screen.findByText('2件を確定しました')).toBeInTheDocument();
    expect(
      dataSource
        .getOrderSummaries()
        .filter((s) => s.status === 'confirmed')
        .map((s) => s.id),
    ).toEqual(['a1', 'a2']);
  });

  it('縮小画像を選ぶと拡大できる', async () => {
    const user = userEvent.setup();
    renderReviews();
    const awaiting = await section('最終承認待ち');
    await user.click(awaiting.getByRole('checkbox', { name: '#1039 をまとめて承認に入れる' }));
    await user.click(screen.getByRole('button', { name: 'まとめて承認' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'まとめて承認（1件）' }));
    await user.click(await dialog.findByRole('button', { name: '#1039 の原本を拡大' }));
    const preview = within(await screen.findByRole('dialog', { name: '#1039 の原本' }));
    expect(preview.getByRole('img', { name: '#1039 の原本 1ページ目' })).toBeInTheDocument();
  });

  it('役割が足りず断られたら (403)、ダイアログを閉じて「この操作の権限がありません」と出す', async () => {
    const user = userEvent.setup();
    const fixture = createFixtureDataSource({ orderSummaries: summaries });
    const dataSource = { ...fixture, approveBatch: () => Promise.reject(new ForbiddenError()) };
    renderApp({ path: '/reviews', dataSource, now });
    const awaiting = await section('最終承認待ち');
    await user.click(awaiting.getByRole('checkbox', { name: '#1039 をまとめて承認に入れる' }));
    await user.click(screen.getByRole('button', { name: 'まとめて承認' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'まとめて承認（1件）' }));
    await user.click(await dialog.findByRole('button', { name: '1件を承認' }));
    expect(await screen.findByText('この操作の権限がありません')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('viewer には「まとめて承認」もチェックボックスも出さない', async () => {
    renderReviews('viewer');
    const awaiting = await section('最終承認待ち');
    expect(awaiting.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'まとめて承認' })).not.toBeInTheDocument();
  });
});
