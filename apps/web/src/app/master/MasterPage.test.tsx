import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import { UnavailableFeatureError, type Role } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

const now = () => Temporal.Instant.from('2026-12-02T01:00:00Z');

function renderMaster({
  role = 'admin' as Role,
  path = '/master',
  orders = [] as ReturnType<typeof orderSummary>[],
} = {}) {
  const dataSource = createFixtureDataSource({ role, now, orderSummaries: orders });
  return { ...renderApp({ path, dataSource }), dataSource, user: userEvent.setup() };
}

async function masterTable() {
  return within(await screen.findByRole('table', { name: '品番マスタ・在庫' }));
}

async function rowOf(code: string) {
  const table = await masterTable();
  const cell = await table.findByRole('rowheader', { name: code });
  return within(cell.closest('tr')!);
}

function csvFile(text: string, name = 'file.csv') {
  return new File([text], name, { type: 'text/csv' });
}

describe('品番マスタ・在庫: 一覧と検索', () => {
  it('品番・品名・単位・単価・種類・製作日数・在庫数 (時点)・仮引当数・入荷予定の列が並ぶ', async () => {
    renderMaster();
    const table = await masterTable();
    const headers = table.getAllByRole('columnheader').map((h) => h.textContent);
    expect(headers).toEqual([
      '品番',
      '品名',
      '単位',
      '単価',
      '種類',
      '製作日数',
      '在庫数',
      '仮引当',
      '入荷予定',
    ]);
    const row = await rowOf('HB-M8-30');
    expect(row.getByText('六角ボルト M8×30 半ねじ')).toBeInTheDocument();
    expect(row.getByText('在庫品')).toBeInTheDocument();
    expect(row.getByText('1,200')).toBeInTheDocument();
    expect(row.getByText(/時点/)).toHaveTextContent('12/1 時点');
    expect(row.getByText('160')).toBeInTheDocument();
    expect(row.getByText('12/7')).toBeInTheDocument();
  });

  it('品番・品名で探すと、検索語を URL に持ち、合う品目だけが並ぶ', async () => {
    const { user, router } = renderMaster();
    await masterTable();
    await user.type(screen.getByRole('searchbox', { name: '品番・品名' }), 'ナット');
    await user.click(screen.getByRole('button', { name: '探す' }));
    await waitFor(() =>
      expect(router.state.location.search).toBe('?q=%E3%83%8A%E3%83%83%E3%83%88'),
    );
    await waitFor(async () => expect((await masterTable()).getAllByRole('row')).toHaveLength(2));
    expect(await rowOf('HN-M8')).toBeTruthy();
  });

  it('URL の検索語から始める。合う品目が無ければそう出す', async () => {
    renderMaster({ path: '/master?q=存在しない' });
    expect(await screen.findByText('条件に合う品目はありません')).toBeInTheDocument();
    expect(screen.getByRole('searchbox', { name: '品番・品名' })).toHaveValue('存在しない');
  });
});

describe('品番マスタ・在庫: 役割による出し分け', () => {
  it.each<Role>(['approver', 'viewer'])(
    '%s には、品番マスタの登録と在庫の取り込みの操作が出ない',
    async (role) => {
      renderMaster({ role });
      await masterTable();
      expect(
        screen.queryByRole('button', { name: '品番マスタをCSVで登録' }),
      ).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: '在庫を取り込む' })).not.toBeInTheDocument();
    },
  );

  it('admin には、両方の操作が出る', async () => {
    renderMaster();
    await masterTable();
    expect(screen.getByRole('button', { name: '品番マスタをCSVで登録' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '在庫を取り込む' })).toBeInTheDocument();
  });
});

describe('品番マスタ・在庫: 品番マスタの CSV 登録', () => {
  it('CSV を選ぶと登録する件数と読めない行が出て、登録すると一覧に並ぶ', async () => {
    const { user } = renderMaster();
    await masterTable();
    await user.click(screen.getByRole('button', { name: '品番マスタをCSVで登録' }));
    const dialog = within(await screen.findByRole('dialog', { name: '品番マスタをCSVで登録' }));
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      'CB-100,特注ブラケット,個,2400,受注生産品,14',
      'X-1,単価なし,個,abc,在庫品,',
    ].join('\n');
    await user.upload(dialog.getByLabelText('品番マスタのCSV'), csvFile(csv));
    expect(await dialog.findByText('1件を登録します')).toBeInTheDocument();
    expect(dialog.getByText('3行目: 単価が数ではありません')).toBeInTheDocument();
    await user.click(dialog.getByRole('button', { name: '登録する' }));
    const row = await rowOf('CB-100');
    expect(row.getByText('受注生産品')).toBeInTheDocument();
    expect(row.getByText('14日')).toBeInTheDocument();
  });

  it('登録できる行が無ければ、登録できない', async () => {
    const { user } = renderMaster();
    await masterTable();
    await user.click(screen.getByRole('button', { name: '品番マスタをCSVで登録' }));
    const dialog = within(await screen.findByRole('dialog', { name: '品番マスタをCSVで登録' }));
    await user.upload(dialog.getByLabelText('品番マスタのCSV'), csvFile('a,b\n1,2'));
    expect(await dialog.findByText(/見出しの行は/)).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: '登録する' })).toBeDisabled();
  });
});

describe('品番マスタ・在庫: 在庫の取り込み', () => {
  const stockCsv = ['品番,在庫数', 'HB-M8-30,999', 'ZZ-9,5', 'HN-M8,abc'].join('\n');

  async function openImport(user: ReturnType<typeof userEvent.setup>) {
    await masterTable();
    await user.click(screen.getByRole('button', { name: '在庫を取り込む' }));
    const dialog = within(await screen.findByRole('dialog', { name: '在庫を取り込む' }));
    await user.upload(
      dialog.getByLabelText('在庫表のファイル（CSV・Excel）'),
      csvFile(stockCsv, 'stock.csv'),
    );
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    await dialog.findByRole('table', { name: '在庫の差分' });
    return dialog;
  }

  it('ファイルを選ぶと、今の在庫数 → 新しい在庫数の差分と、マスタにない品番・読み取れなかった行が分かれて出る', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    const diff = within(dialog.getByRole('table', { name: '在庫の差分' }));
    const row = within(diff.getByRole('rowheader', { name: 'HB-M8-30' }).closest('tr')!);
    expect(row.getByText('1,200')).toBeInTheDocument();
    expect(row.getByRole('spinbutton', { name: 'HB-M8-30の新しい在庫数' })).toHaveValue(999);
    expect(row.getByText('−201')).toBeInTheDocument();
    expect(
      within(dialog.getByRole('region', { name: /^マスタにない品番/ })).getByText('ZZ-9'),
    ).toBeInTheDocument();
    expect(
      within(dialog.getByRole('region', { name: /^読み取れなかった行/ })).getByText(
        '4行目: HN-M8,abc',
      ),
    ).toBeInTheDocument();
  });

  it('反映を押すまで在庫も仮引当も変わらず、直した数で反映される', async () => {
    const { user, dataSource } = renderMaster();
    const before = await dataSource.listInventory('');
    const dialog = await openImport(user);
    const input = dialog.getByRole('spinbutton', { name: 'HB-M8-30の新しい在庫数' });
    await user.clear(input);
    await user.type(input, '950');
    expect(await dataSource.listInventory('')).toEqual(before);
    await user.click(dialog.getByRole('button', { name: '反映' }));
    expect(await dialog.findByText('在庫に反映しました')).toBeInTheDocument();
    const after = await dataSource.listInventory('HB-M8-30');
    expect(after[0]).toMatchObject({ onHand: 950 });
    await user.click(dialog.getByRole('button', { name: '閉じる' }));
    expect((await rowOf('HB-M8-30')).getByText('950')).toBeInTheDocument();
  });

  it('新しい在庫数を空にすると反映できない', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    await user.clear(dialog.getByRole('spinbutton', { name: 'HB-M8-30の新しい在庫数' }));
    expect(dialog.getByRole('button', { name: '反映' })).toBeDisabled();
  });

  it('未反映の過去の CSV 出力から「この在庫表に反映済み」を選べ、反映すると選んだ出力は一覧から消える', async () => {
    const confirmed = orderSummary({
      id: 'c1',
      receiptNo: 1001,
      stage: 'done',
      status: 'confirmed',
      lineCount: 1,
      receivedAt: '2026-12-01T00:00:00Z',
    });
    const { user, dataSource } = renderMaster({ orders: [confirmed] });
    await dataSource.createExport();
    const dialog = await openImport(user);
    const exports = within(dialog.getByRole('group', { name: 'この在庫表に反映済みのCSV出力' }));
    await user.click(exports.getByRole('checkbox', { name: '12/2 10:00 の出力（1件）' }));
    await user.click(dialog.getByRole('button', { name: '反映' }));
    await dialog.findByText('在庫に反映しました');
    expect((await dataSource.getExportStatus()).exports[0]?.reflected_in_import_id).not.toBeNull();
  });

  it('未反映の出力が無ければ、そう出す', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    expect(dialog.getByText('未反映のCSV出力はありません')).toBeInTheDocument();
  });
});

describe('品番マスタ・在庫: まだ使えない機能 (501)', () => {
  const unavailable = () => Promise.reject(new UnavailableFeatureError());

  function renderWith(overrides: Record<string, unknown>) {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    renderApp({ path: '/master', dataSource: { ...fixture, ...overrides } });
    return userEvent.setup();
  }

  it('在庫の一覧が使えなければ、「この機能はまだ使えません」と出す', async () => {
    renderWith({ listInventory: unavailable });
    expect(await screen.findByText('この機能はまだ使えません')).toBeInTheDocument();
    expect(screen.queryByText('読み込んでいます')).not.toBeInTheDocument();
  });

  it('品番マスタの登録が使えなければ、ダイアログに「この機能はまだ使えません」と出す', async () => {
    const user = renderWith({ putProducts: unavailable });
    await masterTable();
    await user.click(screen.getByRole('button', { name: '品番マスタをCSVで登録' }));
    const dialog = within(await screen.findByRole('dialog', { name: '品番マスタをCSVで登録' }));
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      'CB-100,特注ブラケット,個,2400,受注生産品,14',
    ];
    await user.upload(dialog.getByLabelText('品番マスタのCSV'), csvFile(csv.join('\n')));
    await user.click(await dialog.findByRole('button', { name: '登録する' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('この機能はまだ使えません');
    expect(dialog.getByRole('button', { name: '登録する' })).toBeEnabled();
  });

  it('在庫の取り込みが使えなければ、ダイアログに「この機能はまだ使えません」と出す', async () => {
    const user = renderWith({ createInventoryImport: unavailable });
    await masterTable();
    await user.click(screen.getByRole('button', { name: '在庫を取り込む' }));
    const dialog = within(await screen.findByRole('dialog', { name: '在庫を取り込む' }));
    await user.upload(
      dialog.getByLabelText('在庫表のファイル（CSV・Excel）'),
      csvFile('品番,在庫数\nHB-M8-30,1', 'stock.csv'),
    );
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('この機能はまだ使えません');
    expect(dialog.getByRole('button', { name: '差分を見る' })).toBeEnabled();
  });
});
