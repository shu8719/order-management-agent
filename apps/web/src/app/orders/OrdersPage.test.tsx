import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import { ForbiddenError, type OrderSummary, type Role } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

const summaries: OrderSummary[] = [
  orderSummary({
    id: 'o1042',
    receiptNo: 1042,
    customerName: '東山製作所',
    stage: 'matching',
    status: 'needs_review',
    receivedAt: '2026-12-02T00:30:00Z',
    lineCount: 3,
  }),
  orderSummary({
    id: 'o1041',
    receiptNo: 1041,
    customerName: '西川商店',
    stage: 'reply',
    status: 'processing',
    source: 'email',
    receivedAt: '2026-12-02T00:20:00Z',
  }),
  orderSummary({
    id: 'o1040',
    receiptNo: 1040,
    customerName: '北浜工業',
    stage: 'done',
    status: 'confirmed',
    amount: 48600,
    receivedAt: '2026-12-01T05:00:00Z',
  }),
  orderSummary({
    id: 'o1039',
    receiptNo: 1039,
    customerName: '南町金物',
    stage: 'extraction',
    status: 'failed',
    receivedAt: '2026-11-30T05:00:00Z',
  }),
];

function renderOrders(path = '/orders', role: Role = 'approver', orders = summaries) {
  const dataSource = createFixtureDataSource({ role, orderSummaries: orders });
  return { ...renderApp({ path, dataSource }), dataSource };
}

async function table() {
  return within(await screen.findByRole('table', { name: '注文' }));
}

async function rows() {
  const t = await table();
  return t.getAllByRole('row').slice(1);
}

describe('注文一覧: 絞り込みのタブ', () => {
  it('6 つのタブに件数を付ける', async () => {
    renderOrders();
    const tabs = within(await screen.findByRole('navigation', { name: '状態で絞り込む' }));
    expect(await tabs.findByRole('link', { name: 'すべて 4' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(tabs.getByRole('link', { name: '処理中 1' })).toBeInTheDocument();
    expect(tabs.getByRole('link', { name: '確認待ち 1' })).toBeInTheDocument();
    expect(tabs.getByRole('link', { name: '確定 1' })).toBeInTheDocument();
    expect(tabs.getByRole('link', { name: '差し戻し 0' })).toBeInTheDocument();
    expect(tabs.getByRole('link', { name: '失敗 1' })).toBeInTheDocument();
  });

  it('タブを選ぶと、その状態の注文だけになり、URL に残る', async () => {
    const user = userEvent.setup();
    const { router } = renderOrders();
    const tabs = within(await screen.findByRole('navigation', { name: '状態で絞り込む' }));
    await user.click(await tabs.findByRole('link', { name: '失敗 1' }));
    expect(router.state.location.search).toBe('?tab=failed');
    expect(await screen.findByRole('cell', { name: '#1039' })).toBeInTheDocument();
    expect((await rows()).map((row) => within(row).getAllByRole('cell')[0]?.textContent)).toEqual([
      '#1039',
    ]);
  });

  it('URL の絞り込みで開くと、その状態で一覧を出す (再読み込みしても残る)', async () => {
    renderOrders('/orders?tab=review');
    expect(await screen.findByRole('cell', { name: '#1042' })).toBeInTheDocument();
    expect(await rows()).toHaveLength(1);
  });
});

describe('注文一覧: 表', () => {
  it('列は 注文番号・取引先・受信日時・受信方法・明細数・金額・状態・担当・操作', async () => {
    renderOrders();
    const t = await table();
    expect(t.getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      '注文番号',
      '取引先',
      '受信日時',
      '受信方法',
      '明細数',
      '金額',
      '状態',
      '担当',
      '操作',
    ]);
    expect(t.queryByText(/自動確定/)).not.toBeInTheDocument();
  });

  it('新しい順に並べ、状態・担当・操作を出す', async () => {
    renderOrders();
    const [first, second, third, fourth] = await rows();
    const cells = within(first!)
      .getAllByRole('cell')
      .map((c) => c.textContent);
    expect(cells).toEqual([
      '#1042',
      '東山製作所',
      '12/2 9:30',
      'アップロード',
      '3',
      '—',
      '確認待ち',
      '照合係',
      '確認する',
    ]);
    expect(
      within(second!)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(expect.arrayContaining(['メール', '作業中', '回答係', '開く']));
    expect(
      within(third!)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(expect.arrayContaining(['¥48,600', '確定', '—']));
    expect(within(fourth!).getByRole('cell', { name: '失敗' })).toBeInTheDocument();
  });

  it('「確認する」「開く」はその注文の確認画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOrders();
    const [first] = await rows();
    await user.click(within(first!).getByRole('link', { name: '確認する' }));
    expect(router.state.location.pathname).toBe('/orders/o1042/review');
  });

  it('古い順に並べ替えられる', async () => {
    const user = userEvent.setup();
    const { router } = renderOrders();
    await user.selectOptions(await screen.findByLabelText('並び順'), '古い順');
    expect(router.state.location.search).toBe('?sort=oldest');
    expect(await screen.findByRole('cell', { name: '#1039' })).toBeInTheDocument();
    const [first] = await rows();
    expect(within(first!).getAllByRole('cell')[0]).toHaveTextContent('#1039');
  });

  it('注文番号・取引先・品名で検索できる', async () => {
    const user = userEvent.setup();
    const { router } = renderOrders();
    const search = await screen.findByRole('search', { name: '注文を探す' });
    await user.type(within(search).getByLabelText('注文番号・取引先・品名'), '西川');
    await user.click(within(search).getByRole('button', { name: '探す' }));
    expect(router.state.location.search).toBe(`?q=${encodeURIComponent('西川')}`);
    await screen.findByRole('cell', { name: '西川商店' });
    expect(await rows()).toHaveLength(1);
  });

  it('期間を指定できる', async () => {
    const user = userEvent.setup();
    renderOrders();
    const search = within(await screen.findByRole('search', { name: '注文を探す' }));
    await user.type(search.getByLabelText('受信日（から）'), '2026-12-01');
    await user.type(search.getByLabelText('受信日（まで）'), '2026-12-01');
    await user.click(search.getByRole('button', { name: '探す' }));
    await screen.findByRole('cell', { name: '北浜工業' });
    expect(await rows()).toHaveLength(1);
  });

  it('注文がないとき「注文はまだありません」を出す', async () => {
    renderOrders('/orders', 'approver', []);
    expect(await screen.findByText('注文はまだありません')).toBeInTheDocument();
  });

  it('21 件以上はページを送れる', async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 25 }, (_, i) =>
      orderSummary({
        id: `m${i}`,
        receiptNo: 2000 + i,
        receivedAt: `2026-12-01T00:${String(i).padStart(2, '0')}:00Z`,
      }),
    );
    const { router } = renderOrders('/orders', 'approver', many);
    expect(await rows()).toHaveLength(20);
    const pager = within(screen.getByRole('navigation', { name: 'ページ' }));
    expect(pager.getByText('1 / 2 ページ')).toBeInTheDocument();
    await user.click(pager.getByRole('link', { name: '次のページ' }));
    expect(router.state.location.search).toBe('?page=2');
    await screen.findByRole('cell', { name: '#2004' });
    expect(await rows()).toHaveLength(5);
  });
});

describe('注文一覧: CSV 出力', () => {
  it('ほかの担当者が先に出力していたら「出力する確定の注文はありません」と出し、件数を読み直す', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderOrders('/orders');
    const button = await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' });
    // ほかの担当者の出力は注文の要約を変えないので、この画面の件数は古いまま
    await act(() => dataSource.createExport());
    await user.click(button);
    expect(await screen.findByText('出力する確定の注文はありません')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'CSVを出力（確定 0件）' })).toBeDisabled();
  });

  it('画面に戻ってきたら (focus)、出力の状況を読み直す', async () => {
    const { dataSource } = renderOrders('/orders');
    await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' });
    await act(() => dataSource.createExport());
    act(() => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(await screen.findByRole('button', { name: 'CSVを出力（確定 0件）' })).toBeDisabled();
  });

  it('役割が足りず断られたら (403)、「この操作の権限がありません」と出す', async () => {
    const user = userEvent.setup();
    const fixture = createFixtureDataSource({ orderSummaries: summaries });
    const dataSource = { ...fixture, createExport: () => Promise.reject(new ForbiddenError()) };
    renderApp({ path: '/orders', dataSource });
    await user.click(await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' }));
    expect(await screen.findByText('この操作の権限がありません')).toBeInTheDocument();
  });

  it.each(['approver', 'admin'] as const)('%s には CSV 出力のボタンが出る', async (role) => {
    renderOrders('/orders', role);
    expect(
      await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' }),
    ).toBeInTheDocument();
  });

  it('viewer には CSV 出力のボタンを出さない', async () => {
    renderOrders('/orders', 'viewer');
    await rows();
    expect(screen.queryByRole('button', { name: /CSVを出力/ })).not.toBeInTheDocument();
  });

  it('押すと過去の出力の一覧に 1 件増え、何度でもダウンロードし直せる', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderOrders();
    const download = vi.spyOn(dataSource, 'downloadExport');
    const createObjectURL = vi.fn(() => 'blob:csv');
    Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
    await user.click(await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' }));
    expect(await screen.findByRole('button', { name: 'CSVを出力（確定 0件）' })).toBeDisabled();
    const history = within(screen.getByRole('region', { name: '過去の出力' }));
    const again = history.getAllByRole('button', { name: /ダウンロード/ });
    expect(again).toHaveLength(1);
    await user.click(again[0]!);
    await user.click(again[0]!);
    expect(download).toHaveBeenCalledTimes(2);
  });

  it('ダウンロードしたファイルの名前は、出力の時刻 (東京) の juchu-YYYYMMDD-HHMM.csv', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderOrders();
    Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:csv'), revokeObjectURL: vi.fn() });
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      names.push(this.download);
    });
    await user.click(await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' }));
    const history = within(await screen.findByRole('region', { name: '過去の出力' }));
    await user.click(await history.findByRole('button', { name: /ダウンロード/ }));
    const [record] = (await dataSource.getExportStatus()).exports;
    const at = Temporal.Instant.from(record!.created_at).toZonedDateTimeISO('Asia/Tokyo');
    const pad = (n: number) => String(n).padStart(2, '0');
    const stamp = `${at.year}${pad(at.month)}${pad(at.day)}-${pad(at.hour)}${pad(at.minute)}`;
    await waitFor(() => expect(names).toEqual([`juchu-${stamp}.csv`]));
    expect(names[0]).not.toContain(record!.id);
  });

  it.each([
    [
      new Error('network'),
      'CSVをダウンロードできませんでした。しばらくしてからもう一度お試しください',
    ],
    [new ForbiddenError(), 'この操作の権限がありません'],
  ])('ダウンロードに失敗したら (%s)、処理しない拒否にせず「%s」と出す', async (failure, text) => {
    const user = userEvent.setup();
    const fixture = createFixtureDataSource({ orderSummaries: summaries });
    await fixture.createExport();
    const dataSource = { ...fixture, downloadExport: () => Promise.reject(failure) };
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    renderApp({ path: '/orders', dataSource });
    const history = within(await screen.findByRole('region', { name: '過去の出力' }));
    await user.click(await history.findByRole('button', { name: /ダウンロード/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    logged.mockRestore();
  });

  it('思いがけない失敗では「CSVを作れませんでした。しばらくしてからもう一度お試しください」と出し、また押せる', async () => {
    const user = userEvent.setup();
    const fixture = createFixtureDataSource({ orderSummaries: summaries });
    const dataSource = { ...fixture, createExport: () => Promise.reject(new Error('network')) };
    renderApp({ path: '/orders', dataSource });
    const button = await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' });
    await user.click(button);
    expect(
      await screen.findByText('CSVを作れませんでした。しばらくしてからもう一度お試しください'),
    ).toBeInTheDocument();
    expect(button).toBeEnabled();
  });

  it('出力のあとの件数の読み直しに失敗しても、ボタンは押せる状態に戻る', async () => {
    const user = userEvent.setup();
    const fixture = createFixtureDataSource({ orderSummaries: summaries });
    let created = false;
    const dataSource = {
      ...fixture,
      createExport: async () => {
        created = true;
        return fixture.createExport();
      },
      getExportStatus: () =>
        created ? Promise.reject(new Error('network')) : fixture.getExportStatus(),
    };
    renderApp({ path: '/orders', dataSource });
    const button = await screen.findByRole('button', { name: 'CSVを出力（確定 1件）' });
    await user.click(button);
    await waitFor(() => expect(created).toBe(true));
    await waitFor(() => expect(button).toBeEnabled());
  });
});
