import {
  applyRequestOf,
  canApply,
  importReducer,
  initialImport,
  type ImportState,
  type InventoryDraft,
} from './inventory-import';

const draft: InventoryDraft = {
  id: 'import-1',
  as_of: '2026-12-02',
  status: 'draft',
  file_name: 'zaiko.csv',
  version: 1,
  created_at: '2026-12-02',
  applied_at: null,
  reflected_export_ids: [],
  rows: [
    { product_id: 'p1', product_code: 'HB-M8-30', current: 120, new: 300, unchanged: false },
    { product_id: 'p2', product_code: 'HN-M8', current: 40, new: 40, unchanged: true },
  ],
  unknown_codes: ['ZZ-9'],
  unreadable_rows: [{ row_no: 5, raw: 'abc', reason: '数ではない' }],
};

function reviewing(): Extract<ImportState, { step: 'review' }> {
  const state = importReducer(initialImport, { type: 'draft/received', draft });
  if (state.step !== 'review') throw new Error('review にならない');
  return state;
}

describe('在庫の取り込みの手順 (ファイル選択 → 差分の確認 → 反映)', () => {
  it('はじめはファイル選択', () => {
    expect(initialImport).toEqual({ step: 'select' });
  });

  it('入口から差分が届くと、差分の確認になる (まだ何も反映しない)', () => {
    const state = reviewing();
    expect(state.rows.map((r) => r.new)).toEqual([300, 40]);
    expect(state.asOf).toBe('2026-12-02');
    expect(state.reflectedExportIds).toEqual([]);
  });

  it('差分の新しい在庫数を直せる', () => {
    const state = importReducer(reviewing(), {
      type: 'row/changed',
      productCode: 'HB-M8-30',
      value: 280,
    });
    expect(state.step === 'review' && state.rows[0]?.new).toBe(280);
  });

  it('反映済みの CSV 出力を選び、選び直せる', () => {
    let state: ImportState = reviewing();
    state = importReducer(state, { type: 'export/toggled', exportId: 'e1', checked: true });
    state = importReducer(state, { type: 'export/toggled', exportId: 'e2', checked: true });
    state = importReducer(state, { type: 'export/toggled', exportId: 'e1', checked: false });
    expect(state.step === 'review' && state.reflectedExportIds).toEqual(['e2']);
  });

  it('反映のリクエストは、直した差分と選んだ出力を送る', () => {
    let state: ImportState = reviewing();
    state = importReducer(state, { type: 'row/changed', productCode: 'HN-M8', value: 35 });
    state = importReducer(state, { type: 'export/toggled', exportId: 'e1', checked: true });
    if (state.step !== 'review') throw new Error();
    expect(applyRequestOf(state)).toEqual({
      version: 1,
      as_of: '2026-12-02',
      rows: [
        { product_id: 'p1', product_code: 'HB-M8-30', current: 120, new: 300, unchanged: false },
        { product_id: 'p2', product_code: 'HN-M8', current: 40, new: 35, unchanged: true },
      ],
      reflected_export_ids: ['e1'],
    });
  });

  it('反映が済むと applied、やめるとファイル選択に戻る', () => {
    expect(importReducer(reviewing(), { type: 'applied' }).step).toBe('applied');
    expect(importReducer(reviewing(), { type: 'cancelled' })).toEqual({ step: 'select' });
  });

  it('新しい在庫数が 0 以上の整数で、時点の日付があり、反映する行があるときだけ反映できる', () => {
    expect(canApply(reviewing())).toBe(true);
    expect(
      canApply(
        importReducer(reviewing(), {
          type: 'row/changed',
          productCode: 'HN-M8',
          value: Number.NaN,
        }),
      ),
    ).toBe(false);
    expect(
      canApply(
        importReducer(reviewing(), { type: 'row/changed', productCode: 'HN-M8', value: -1 }),
      ),
    ).toBe(false);
    expect(canApply(importReducer(reviewing(), { type: 'asOf/changed', value: '' }))).toBe(false);
    const empty = importReducer(initialImport, {
      type: 'draft/received',
      draft: { ...draft, rows: [] },
    });
    expect(canApply(empty)).toBe(false);
  });
});
