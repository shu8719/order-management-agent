import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import {
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  type InventoryRow,
  type Role,
} from '../shared/data/data-source';
import { ApiError } from '../shared/live/api-client';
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
      expect(screen.queryByRole('button', { name: '在庫数を直す' })).not.toBeInTheDocument();
    },
  );

  it('admin には、品番マスタの登録・在庫数の手直し・在庫の取り込みの操作が出る', async () => {
    renderMaster();
    await masterTable();
    expect(screen.getByRole('button', { name: '品番マスタをCSVで登録' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '在庫数を直す' })).toBeInTheDocument();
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

  it('サーバーが行を断ったら (422)、CSV の行番号と項目ごとの文を出し、何も登録しない', async () => {
    const { user, dataSource } = renderMaster();
    await masterTable();
    await user.click(screen.getByRole('button', { name: '品番マスタをCSVで登録' }));
    const dialog = within(await screen.findByRole('dialog', { name: '品番マスタをCSVで登録' }));
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      'CB-100,特注ブラケット,個,2400,受注生産品,14',
      'CB-100,特注ブラケット 改,個,2600,受注生産品,14',
    ].join('\n');
    await user.upload(dialog.getByLabelText('品番マスタのCSV'), csvFile(csv));
    await user.click(await dialog.findByRole('button', { name: '登録する' }));
    const alert = await dialog.findByRole('alert');
    expect(alert).toHaveTextContent('登録できませんでした。次の行を直してください');
    expect(within(alert).getByText('3行目: 品番がほかの行と重なっています')).toBeInTheDocument();
    expect(await dataSource.listInventory('CB-100')).toEqual([]);
  });

  it('行の分からない 422 は、もう一度試すよう知らせる', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const putProducts = () => Promise.reject(new InvalidRowsError([]));
    renderApp({ path: '/master', dataSource: { ...fixture, putProducts } });
    const user = userEvent.setup();
    await masterTable();
    await user.click(screen.getByRole('button', { name: '品番マスタをCSVで登録' }));
    const dialog = within(await screen.findByRole('dialog', { name: '品番マスタをCSVで登録' }));
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      'CB-100,特注ブラケット,個,2400,受注生産品,14',
    ];
    await user.upload(dialog.getByLabelText('品番マスタのCSV'), csvFile(csv.join('\n')));
    await user.click(await dialog.findByRole('button', { name: '登録する' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(
      '登録できませんでした。しばらくしてからもう一度お試しください',
    );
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

describe('品番マスタ・在庫: 在庫数を直す', () => {
  async function openEdit(user: ReturnType<typeof userEvent.setup>) {
    await masterTable();
    await user.click(screen.getByRole('button', { name: '在庫数を直す' }));
    return within(await screen.findByRole('dialog', { name: '在庫数を直す' }));
  }

  it('在庫品を選ぶと今の在庫数が出て、新しい在庫数を保存すると一覧が今日の時点で変わる', async () => {
    const { user } = renderMaster();
    const dialog = await openEdit(user);
    const product = dialog.getByRole('combobox', { name: '品番' });
    // 受注生産品は在庫を持たないので選べない
    expect(within(product).queryByRole('option', { name: /CB-/ })).not.toBeInTheDocument();
    await user.selectOptions(product, 'HN-M8 六角ナット M8');
    expect(dialog.getByText(/^今の在庫数/)).toHaveTextContent('今の在庫数 800（12/1 時点）');
    const count = dialog.getByRole('spinbutton', { name: '新しい在庫数' });
    await user.type(count, '30');
    await user.click(dialog.getByRole('button', { name: '保存' }));
    const row = await rowOf('HN-M8');
    expect(await row.findByText('30')).toBeInTheDocument();
    expect(row.getByText(/時点/)).toHaveTextContent('12/2 時点');
    expect(screen.queryByRole('dialog', { name: '在庫数を直す' })).not.toBeInTheDocument();
  });

  it('新しい在庫数が仮引当より少ないと、止めずに知らせる', async () => {
    const { user } = renderMaster();
    const dialog = await openEdit(user);
    await user.selectOptions(dialog.getByRole('combobox', { name: '品番' }), 'HN-M8 六角ナット M8');
    const count = dialog.getByRole('spinbutton', { name: '新しい在庫数' });
    const warning = '仮引当（200）より少ない数です。ほかの注文に約束した分が足りなくなります。';
    await user.type(count, '200');
    expect(dialog.queryByText(warning)).not.toBeInTheDocument();
    await user.clear(count);
    await user.type(count, '150');
    expect(dialog.getByText(warning)).toBeInTheDocument();
    expect(count).toHaveAccessibleDescription(warning);
    expect(dialog.getByRole('button', { name: '保存' })).toBeEnabled();
    await user.click(dialog.getByRole('button', { name: '保存' }));
    expect(await (await rowOf('HN-M8')).findByText('150')).toBeInTheDocument();
  });

  it.each(['', '-1', '1.5'])('新しい在庫数が「%s」なら保存できない', async (value) => {
    const { user } = renderMaster();
    const dialog = await openEdit(user);
    if (value !== '')
      await user.type(dialog.getByRole('spinbutton', { name: '新しい在庫数' }), value);
    expect(dialog.getByRole('button', { name: '保存' })).toBeDisabled();
  });

  it.each([
    ['読み込み中', () => new Promise<never>(() => undefined)],
    ['読み込めなかった', () => Promise.reject(new Error('network'))],
  ])('一覧が%sときは、在庫数を直すを押せない', async (_label, listInventory) => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    renderApp({ path: '/master', dataSource: { ...fixture, listInventory } });
    expect(await screen.findByRole('button', { name: '在庫数を直す' })).toBeDisabled();
    logged.mockRestore();
  });

  it('行の分からない 422 は、もう一度試すよう知らせる', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const putInventory = () => Promise.reject(new InvalidRowsError([]));
    renderApp({ path: '/master', dataSource: { ...fixture, putInventory } });
    const user = userEvent.setup();
    const dialog = await openEdit(user);
    await user.type(dialog.getByRole('spinbutton', { name: '新しい在庫数' }), '5');
    await user.click(dialog.getByRole('button', { name: '保存' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(
      '保存できませんでした。しばらくしてからもう一度お試しください',
    );
  });

  it('サーバーが断ったら (422)、項目の文を出して閉じない', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const putInventory = () =>
      Promise.reject(new InvalidRowsError([{ index: 0, field: 'on_hand', type: 'value_error' }]));
    renderApp({ path: '/master', dataSource: { ...fixture, putInventory } });
    const user = userEvent.setup();
    const dialog = await openEdit(user);
    await user.type(dialog.getByRole('spinbutton', { name: '新しい在庫数' }), '5');
    await user.click(dialog.getByRole('button', { name: '保存' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(
      '在庫数は 0 以上の整数にしてください',
    );
  });
});

describe('品番マスタ・在庫: 本物版の在庫', () => {
  it('仮引当数と入荷予定を並べ、在庫の行が無い在庫品は「なし」と出す', async () => {
    const fixture = createFixtureDataSource({ role: 'viewer', now });
    const [first, second] = await fixture.listProducts();
    const rows: InventoryRow[] = [
      {
        product: first!,
        onHand: 30,
        asOf: '2026-12-03',
        provisional: 160,
        incoming: [{ date: '2026-12-14', quantity: 200 }],
      },
      { product: second!, onHand: null, asOf: null, provisional: null, incoming: [] },
    ];
    renderApp({ path: '/master', dataSource: { ...fixture, listInventory: async () => rows } });
    const row = await rowOf(first!.code);
    expect(row.getByText('30')).toBeInTheDocument();
    expect(row.getByText(/時点/)).toHaveTextContent('12/3 時点');
    expect(row.getByText('160')).toBeInTheDocument();
    expect(row.getByRole('listitem')).toHaveTextContent('12/14・200');
    expect((await rowOf(second!.code)).getAllByText('なし')).toHaveLength(4);
  });

  it('一覧を読み込めなければ、処理しない拒否にせず、読み込めなかったと出す', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    renderApp({
      path: '/master',
      dataSource: { ...fixture, listInventory: () => Promise.reject(new Error('network')) },
    });
    expect(
      await screen.findByText(
        '品番マスタ・在庫を読み込めませんでした。しばらくしてからもう一度お試しください',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText('読み込んでいます')).not.toBeInTheDocument();
    logged.mockRestore();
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
        '4行目: HN-M8,abc（読み取れない行）',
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

  it('写真を選ぶ入口は出さない (CSV と Excel だけ)', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    await user.click(dialog.getByRole('button', { name: 'やめる' }));
    await user.click(screen.getByRole('button', { name: '在庫を取り込む' }));
    const input = (await screen.findByLabelText(
      '在庫表のファイル（CSV・Excel）',
    )) as HTMLInputElement;
    expect(input.accept).toBe('.csv,.xlsx,text/csv');
    expect(screen.queryByText(/写真/)).not.toBeInTheDocument();
  });

  it('反映するまで何も変わらないことを、差分の確認にも書く', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    expect(dialog.getByText(/反映するまで、在庫も仮引当も変わりません/)).toBeInTheDocument();
  });

  it('在庫数の時点の既定は今 (東京の日時)。反映には、オフセット付きの日時を送る', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const apply = vi.fn(fixture.applyInventoryImport);
    renderApp({ path: '/master', dataSource: { ...fixture, applyInventoryImport: apply } });
    const user = userEvent.setup();
    const dialog = await openImport(user);
    const asOf = dialog.getByLabelText('在庫数の時点');
    expect(asOf).toHaveValue('2026-12-02T10:00');
    await user.click(dialog.getByRole('button', { name: '反映' }));
    await dialog.findByText('在庫に反映しました');
    expect(apply.mock.calls[0]?.[1].as_of).toBe('2026-12-02T10:00:00+09:00');
  });

  it('変わらない行は「変更なし」と出し、数を直して今と同じにしても、違う数にしても追従する', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    const row = within(dialog.getByRole('rowheader', { name: 'HB-M8-30' }).closest('tr')!);
    expect(row.queryByText('変更なし')).not.toBeInTheDocument();
    const input = row.getByRole('spinbutton', { name: 'HB-M8-30の新しい在庫数' });
    await user.clear(input);
    await user.type(input, '1200');
    expect(row.getByText('変更なし')).toBeInTheDocument();
    await user.clear(input);
    await user.type(input, '1100');
    expect(row.queryByText('変更なし')).not.toBeInTheDocument();
    expect(row.getByText('−100')).toBeInTheDocument();
  });

  it('やめるを押すと、下書きを取り消して閉じ、在庫は変わらない', async () => {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    const discard = vi.fn(fixture.discardInventoryImport);
    renderApp({ path: '/master', dataSource: { ...fixture, discardInventoryImport: discard } });
    const user = userEvent.setup();
    const before = await fixture.listInventory('');
    const dialog = await openImport(user);
    await user.click(dialog.getByRole('button', { name: 'やめる' }));
    await waitFor(() => expect(discard).toHaveBeenCalledWith('import-1', 1));
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '在庫を取り込む' })).not.toBeInTheDocument(),
    );
    expect(await fixture.listInventory('')).toEqual(before);
  });

  it('未反映の出力が無ければ、そう出す', async () => {
    const { user } = renderMaster();
    const dialog = await openImport(user);
    expect(dialog.getByText('未反映のCSV出力はありません')).toBeInTheDocument();
  });
});

describe('品番マスタ・在庫: 在庫の取り込みを断られたとき', () => {
  function renderWith(overrides: Record<string, unknown>) {
    const fixture = createFixtureDataSource({ role: 'admin', now });
    renderApp({ path: '/master', dataSource: { ...fixture, ...overrides } });
    return { user: userEvent.setup(), fixture };
  }

  async function chooseFile(user: ReturnType<typeof userEvent.setup>, name = 'stock.csv') {
    await masterTable();
    await user.click(screen.getByRole('button', { name: '在庫を取り込む' }));
    const dialog = within(await screen.findByRole('dialog', { name: '在庫を取り込む' }));
    await user.upload(
      dialog.getByLabelText('在庫表のファイル（CSV・Excel）'),
      csvFile('品番,在庫数\nHB-M8-30,1', name),
    );
    return dialog;
  }

  it.each([
    ['unsupported_type', 'この形式のファイルは取り込めません'],
    ['too_large', 'ファイルが大きすぎます（5MB まで）'],
    ['too_many_rows', '行が多すぎます（20,000 行まで）'],
    ['no_header', '見出しの行が見つかりません'],
    ['empty', '取り込める行がありません'],
  ] as const)('ファイルを断られた理由 %s を、日本語の文でダイアログに出す', async (code, text) => {
    const { user } = renderWith({
      createInventoryImport: () => Promise.reject(new ImportRejectedError(code)),
    });
    const dialog = await chooseFile(user);
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(text);
    expect(dialog.getByRole('button', { name: '差分を見る' })).toBeEnabled();
  });

  it('反映を 409 (version_conflict) で断られたら、その文を出し、差分の確認に残る', async () => {
    const { user } = renderWith({
      applyInventoryImport: () => Promise.reject(new ImportConflictError('version_conflict')),
    });
    const dialog = await chooseFile(user);
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    await dialog.findByRole('table', { name: '在庫の差分' });
    await user.click(dialog.getByRole('button', { name: '反映' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(
      'ほかの人が先にこの取り込みを変えました',
    );
    expect(dialog.queryByText('在庫に反映しました')).not.toBeInTheDocument();
  });

  it('反映を 409 (invalid_state) で断られたら、反映済みか取り消し済みと出す', async () => {
    const { user } = renderWith({
      applyInventoryImport: () => Promise.reject(new ImportConflictError('invalid_state')),
    });
    const dialog = await chooseFile(user);
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    await dialog.findByRole('table', { name: '在庫の差分' });
    await user.click(dialog.getByRole('button', { name: '反映' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('選んだ CSV 出力がすでに反映済み');
  });

  it.each([
    ['アップロード', 'createInventoryImport'],
    ['反映', 'applyInventoryImport'],
  ] as const)(
    '%s が 5xx・通信の失敗でも、汎用の文を出し、未処理の拒否にしない',
    async (_name, method) => {
      const { user } = renderWith({
        [method]: () => Promise.reject(new ApiError(503, null)),
      });
      const dialog = await chooseFile(user);
      await user.click(dialog.getByRole('button', { name: '差分を見る' }));
      if (method === 'applyInventoryImport') {
        await dialog.findByRole('table', { name: '在庫の差分' });
        await user.click(dialog.getByRole('button', { name: '反映' }));
      }
      expect(await dialog.findByRole('alert')).toHaveTextContent('取り込めませんでした');
    },
  );

  it('知らない理由の 400 でも、空でない文を出す', async () => {
    const { user } = renderWith({
      createInventoryImport: () => Promise.reject(new ImportRejectedError('nope' as never)),
    });
    const dialog = await chooseFile(user);
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('取り込めませんでした');
  });

  it('行の誤り (422) は、直し方の文で出す', async () => {
    const { user } = renderWith({
      applyInventoryImport: () => Promise.reject(new InvalidRowsError([])),
    });
    const dialog = await chooseFile(user);
    await user.click(dialog.getByRole('button', { name: '差分を見る' }));
    await dialog.findByRole('table', { name: '在庫の差分' });
    await user.click(dialog.getByRole('button', { name: '反映' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('反映できない行があります');
  });

  it('「まだ使えません」の文は出ない (在庫の取り込みはもう使える)', async () => {
    renderMaster();
    await masterTable();
    expect(screen.queryByText('この機能はまだ使えません')).not.toBeInTheDocument();
  });
});
