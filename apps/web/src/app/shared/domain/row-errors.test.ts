import { InvalidRowsError } from '../data/data-source';
import {
  customerFieldLabels,
  inventoryFieldLabels,
  productFieldLabels,
  rowErrorLines,
} from './row-errors';

const product = {
  code: 'P-1001',
  name: '六角ボルト',
  unit: '本',
  unit_price: 12,
  kind: 'stock',
  lead_time_days: null,
};

function rows(...items: { index: number | null; field: string | null; type: string }[]) {
  return new InvalidRowsError(items);
}

describe('行の誤り (422) の文', () => {
  it('行番号を付けて、項目ごとの文にする (サーバーの msg は使わない)', () => {
    const error = rows(
      { index: 0, field: 'unit_price', type: 'value_error' },
      { index: 1, field: 'kind', type: 'literal_error' },
      { index: 1, field: 'lead_time_days', type: 'int_parsing' },
    );
    expect(
      rowErrorLines(error, productFieldLabels, [product, product], (index) => index + 2),
    ).toEqual([
      '2行目: 単価は 0 以上の整数にしてください',
      '3行目: 種類は「在庫品」か「受注生産品」にしてください',
      '3行目: 製作日数は 0 以上の整数にしてください',
    ]);
  });

  it('品番・品名・単位は、空なら入力を求め、品番が空でなければ重なりを知らせる', () => {
    const error = rows(
      { index: 0, field: 'code', type: 'value_error' },
      { index: 1, field: 'code', type: 'value_error' },
      { index: 1, field: 'name', type: 'value_error' },
    );
    const sent = [
      { ...product, code: '  ' },
      { ...product, name: '' },
    ];
    expect(rowErrorLines(error, productFieldLabels, sent)).toEqual([
      '品番を入力してください',
      '品番がほかの行と重なっています',
      '品名を入力してください',
    ]);
  });

  it('取引先と在庫数は、それぞれの項目の名前で出す', () => {
    expect(
      rowErrorLines(rows({ index: 0, field: 'code', type: 'value_error' }), customerFieldLabels, [
        { code: '', name: '新町商事', email: null, fax: null },
      ]),
    ).toEqual(['取引先コードを入力してください']);
    expect(
      rowErrorLines(
        rows(
          { index: 0, field: 'on_hand', type: 'value_error' },
          { index: 0, field: 'product_id', type: 'value_error' },
        ),
        inventoryFieldLabels,
        [{ product_id: 'p1', on_hand: -1 }],
      ),
    ).toEqual(['在庫数は 0 以上の整数にしてください', 'この品番はマスタにありません']);
  });

  it('項目が無い・知らない項目・足りない項目は、分かる範囲の文にし、同じ文は 1 つにまとめる', () => {
    const error = rows(
      { index: null, field: null, type: 'list_type' },
      { index: 0, field: 'fax', type: 'string_type' },
      { index: 0, field: 'name', type: 'missing' },
      { index: 1, field: 'fax', type: 'string_type' },
    );
    expect(rowErrorLines(error, customerFieldLabels, [])).toEqual([
      '内容を受け付けられませんでした',
      '取引先の名前がありません',
    ]);
  });
});
