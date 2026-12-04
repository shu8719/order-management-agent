import { orderSummary } from '../../../test/order-summary';
import {
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  InviteError,
  LastAdminError,
} from './data-source';
import { createFixtureDataSource } from './fixture-data-source';

function csvFile(text: string, name = 'stock.csv') {
  return new File([text], name, { type: 'text/csv' });
}

describe('架空データ版の入口: 品番マスタと在庫', () => {
  it('在庫の一覧は、品番・品名・在庫数とその時点・仮引当数・入荷予定を返し、品番・品名で探せる', async () => {
    const source = createFixtureDataSource();
    const all = await source.listInventory('');
    expect(all.length).toBeGreaterThan(5);
    expect(all[0]).toMatchObject({ product: { code: 'HB-M8-30' }, onHand: expect.any(Number) });
    expect((await source.listInventory('ナット')).map((row) => row.product.code)).toEqual([
      'HN-M8',
    ]);
  });

  it('品番マスタを一括で登録し直せる', async () => {
    const source = createFixtureDataSource();
    const before = await source.listProducts();
    await source.putProducts([
      {
        code: 'CB-100',
        name: '特注ブラケット',
        unit: '個',
        unit_price: 2400,
        kind: 'make_to_order',
        lead_time_days: 14,
      },
    ]);
    expect((await source.listInventory('CB-100'))[0]?.product.name).toBe('特注ブラケット');
    // 送らなかった品番は残る (backend と同じく消さない)
    expect(await source.listProducts()).toHaveLength(before.length + 1);
  });

  it('品番の重なり (前後の空白を除く)・空の品名・負の単価は、行の誤りで断り、何も登録しない', async () => {
    const source = createFixtureDataSource();
    const before = await source.listProducts();
    const row = {
      code: 'X-1',
      name: '部品',
      unit: '個',
      unit_price: 1,
      kind: 'stock' as const,
      lead_time_days: null,
    };
    const error = await source
      .putProducts([
        row,
        { ...row, code: ' X-1 ', name: ' ' },
        { ...row, code: 'x-1', unit_price: -1 },
      ])
      .catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(InvalidRowsError);
    expect((error as InvalidRowsError).rows).toEqual([
      { index: 1, field: 'code', type: 'value_error' },
      { index: 1, field: 'name', type: 'value_error' },
      { index: 2, field: 'unit_price', type: 'value_error' },
    ]);
    expect(await source.listProducts()).toEqual(before);
  });

  it('在庫数を直すと、今日の時点の在庫数になり、仮引当と入荷予定は変わらない', async () => {
    const source = createFixtureDataSource({
      now: () => Temporal.Instant.from('2026-12-02T01:00:00Z'),
    });
    const [before] = await source.listInventory('HB-M8-30');
    await source.putInventory([{ product_id: before!.product.id, on_hand: 30 }]);
    const [after] = await source.listInventory('HB-M8-30');
    expect(after).toEqual({ ...before, onHand: 30, asOf: '2026-12-02' });
    await expect(
      source.putInventory([{ product_id: before!.product.id, on_hand: -1 }]),
    ).rejects.toBeInstanceOf(InvalidRowsError);
    await expect(source.putInventory([{ product_id: 'nope', on_hand: 1 }])).rejects.toBeInstanceOf(
      InvalidRowsError,
    );
  });
});

describe('架空データ版の入口: 在庫の取り込み', () => {
  const stockCsv = ['品番,在庫数', 'HB-M8-30,999', 'ZZ-9,5', 'HN-M8,abc'].join('\n');

  it('ファイルから差分の下書きを作る。マスタにない品番と読み取れなかった行を分ける', async () => {
    const source = createFixtureDataSource();
    const draft = await source.createInventoryImport(csvFile(stockCsv));
    expect(draft.status).toBe('draft');
    expect(draft.rows).toEqual([
      expect.objectContaining({ product_code: 'HB-M8-30', new: 999, current: expect.any(Number) }),
    ]);
    expect(draft.unknown_codes).toEqual(['ZZ-9']);
    expect(draft.unreadable_rows).toEqual([
      { row_no: 4, raw: 'HN-M8,abc', reason: '読み取れない行' },
    ]);
    // 時点は反映のときに決める (本物版の下書きと同じく、はじめは無い)
    expect(draft.as_of).toBeNull();
    expect(draft.file_name).toBe('stock.csv');
  });

  it('本物版と同じく、ファイル全体は理由つきで断る (形式・空・見出しが無い)', async () => {
    const source = createFixtureDataSource();
    const reject = (file: File) =>
      source.createInventoryImport(file).catch((caught: unknown) => caught);
    const code = async (file: File) => ((await reject(file)) as ImportRejectedError).code;
    expect(await code(new File(['x'], 'stock.xls'))).toBe('unsupported_type');
    expect(await code(csvFile(''))).toBe('empty');
    expect(await code(csvFile('品番,在庫数'))).toBe('empty');
    expect(await code(csvFile('名前,数\nA,1'))).toBe('no_header');
    expect(await reject(csvFile('名前,数\nA,1'))).toBeInstanceOf(ImportRejectedError);
  });

  it('反映は、下書きの版が違えば version_conflict、反映済みなら invalid_state で断る', async () => {
    const source = createFixtureDataSource();
    const draft = await source.createInventoryImport(csvFile(stockCsv));
    const request = { version: draft.version, rows: draft.rows, reflected_export_ids: [] };
    const conflict = await source
      .applyInventoryImport(draft.id, { ...request, version: draft.version + 1 })
      .catch((caught: unknown) => caught);
    expect(conflict).toBeInstanceOf(ImportConflictError);
    expect((conflict as ImportConflictError).code).toBe('version_conflict');
    await source.applyInventoryImport(draft.id, request);
    const again = await source
      .applyInventoryImport(draft.id, request)
      .catch((caught: unknown) => caught);
    expect((again as ImportConflictError).code).toBe('invalid_state');
  });

  it('取り消すと何も変わらず、取り消した下書きは反映できない', async () => {
    const source = createFixtureDataSource();
    const before = await source.listInventory('');
    const draft = await source.createInventoryImport(csvFile(stockCsv));
    const discarded = await source.discardInventoryImport(draft.id, draft.version);
    expect(discarded.status).toBe('discarded');
    expect(await source.listInventory('')).toEqual(before);
    await expect(
      source.applyInventoryImport(draft.id, {
        version: discarded.version,
        rows: draft.rows,
        reflected_export_ids: [],
      }),
    ).rejects.toBeInstanceOf(ImportConflictError);
  });

  it('下書きを作っただけでは在庫も仮引当も変わらず、反映すると変わる', async () => {
    const source = createFixtureDataSource();
    const before = (await source.listInventory('HB-M8-30'))[0]!;
    const draft = await source.createInventoryImport(csvFile(stockCsv));
    expect((await source.listInventory('HB-M8-30'))[0]).toEqual(before);
    await source.applyInventoryImport(draft.id, {
      version: draft.version,
      as_of: '2026-12-02T10:30:00+09:00',
      rows: draft.rows,
      reflected_export_ids: [],
    });
    expect((await source.listInventory('HB-M8-30'))[0]).toMatchObject({
      onHand: 999,
      asOf: '2026-12-02',
    });
  });

  it('反映済みの CSV 出力を選ぶと、その出力に入っていた注文の仮引当が片付き、出力に印が付く', async () => {
    const confirmed = orderSummary({
      id: 'c1',
      receiptNo: 1001,
      stage: 'done',
      status: 'confirmed',
      lineCount: 1,
    });
    const source = createFixtureDataSource({ orderSummaries: [confirmed] });
    const exported = await source.createExport();
    const productId = (await source.getOrder('c1')).lines[0]!.product_id!;
    const provisionalBefore = (await source.listInventory('')).find(
      (r) => r.product.id === productId,
    )!.provisional!;
    const draft = await source.createInventoryImport(csvFile('品番,在庫数\nHB-M8-30,1'));
    await source.applyInventoryImport(draft.id, {
      version: draft.version,
      as_of: '2026-12-02T10:30:00+09:00',
      rows: draft.rows,
      reflected_export_ids: [exported.id],
    });
    const after = (await source.listInventory('')).find((r) => r.product.id === productId)!;
    expect(after.provisional).toBeLessThan(provisionalBefore);
    expect((await source.getExportStatus()).exports[0]?.reflected_in_import_id).toBe(draft.id);
  });
});

describe('架空データ版の入口: 設定・取引先・利用者', () => {
  it('設定を読んで変えられる', async () => {
    const source = createFixtureDataSource();
    const settings = await source.getSettings();
    expect(settings.review_criteria.extraction_confidence_min).toBe(0.85);
    await source.putSettings({ ...settings, csv_encoding: 'utf-8-sig' });
    expect((await source.getSettings()).csv_encoding).toBe('utf-8-sig');
  });

  it('取引先を登録し直せる', async () => {
    const source = createFixtureDataSource();
    const before = await source.listCustomers();
    await source.putCustomers([{ code: 'C999', name: '新町商事', email: null, fax: null }]);
    const after = await source.listCustomers();
    expect(after.map((c) => c.name)).toContain('新町商事');
    expect(after).toHaveLength(before.length + 1);
  });

  it('利用者を役割を決めて招待し、停止できる。最後の管理者は停止できない', async () => {
    const source = createFixtureDataSource();
    const invited = await source.inviteUser({
      email: 'kato@example.com',
      display_name: '加藤 一',
      role: 'viewer',
    });
    expect(invited).toMatchObject({ role: 'viewer', active: true });
    expect((await source.deactivateUser(invited.uid)).active).toBe(false);
    await expect(source.deactivateUser('fixture-admin')).rejects.toBeInstanceOf(LastAdminError);
  });

  it('登録済みのメールアドレスへの招待は InviteError (conflict)', async () => {
    const source = createFixtureDataSource();
    const error = await source
      .inviteUser({ email: 'sato@example.com', display_name: '佐藤', role: 'viewer' })
      .catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(InviteError);
    expect((error as InviteError).code).toBe('conflict');
  });
});
