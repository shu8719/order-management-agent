import {
  customerDuplicatesOf,
  newCustomerOf,
  criteriaFieldsOf,
  criteriaOf,
  columnMapFieldsOf,
  columnMapOf,
  csvColumnChoices,
  toggleColumn,
} from './settings-form';

describe('確認の基準のフォーム', () => {
  const criteria = {
    extraction_confidence_min: 0.85,
    match_similarity_min: 0.5,
    match_margin_min: 0.05,
    quantity_ratio_max: 5,
  };

  it('割合を % にして入力欄に出す', () => {
    expect(criteriaFieldsOf(criteria)).toEqual({
      confidence: '85',
      similarity: '50',
      margin: '5',
      ratio: '5',
    });
  });

  it('1位と2位の差は小数1桁の % まで出す (0.035 は 3.5)', () => {
    expect(criteriaFieldsOf({ ...criteria, match_margin_min: 0.035 }).margin).toBe('3.5');
    expect(criteriaFieldsOf({ ...criteria, match_margin_min: 0.004 }).margin).toBe('0.4');
  });

  it('入力欄の値を割合に戻す', () => {
    expect(
      criteriaOf({ confidence: '90', similarity: '45', margin: '3', ratio: '3.5' }, criteria),
    ).toEqual({
      extraction_confidence_min: 0.9,
      match_similarity_min: 0.45,
      match_margin_min: 0.03,
      quantity_ratio_max: 3.5,
    });
    expect(
      criteriaOf({ confidence: '85', similarity: '50', margin: '0.7', ratio: '5' }, criteria)
        ?.match_margin_min,
    ).toBe(0.007);
  });

  it('変えていない欄は、元の値をそのまま残す (表示で丸めた分を書き戻さない)', () => {
    const precise = {
      extraction_confidence_min: 0.855,
      match_similarity_min: 0.505,
      match_margin_min: 0.0355,
      quantity_ratio_max: 5,
    };
    const fields = criteriaFieldsOf(precise);
    expect(fields).toEqual({ confidence: '86', similarity: '51', margin: '3.6', ratio: '5' });
    expect(criteriaOf(fields, precise)).toEqual(precise);
    expect(criteriaOf({ ...fields, confidence: '90' }, precise)).toEqual({
      ...precise,
      extraction_confidence_min: 0.9,
    });
  });

  it.each([
    { confidence: '', similarity: '50', margin: '5', ratio: '5' },
    { confidence: '101', similarity: '50', margin: '5', ratio: '5' },
    { confidence: '85', similarity: '-1', margin: '5', ratio: '5' },
    { confidence: '85.5', similarity: '50', margin: '5', ratio: '5' },
    { confidence: '85', similarity: '50', margin: '', ratio: '5' },
    { confidence: '85', similarity: '50', margin: '101', ratio: '5' },
    { confidence: '85', similarity: '50', margin: '3.55', ratio: '5' },
    { confidence: '85', similarity: '50', margin: '-0.1', ratio: '5' },
    { confidence: '85', similarity: '50.5', margin: '5', ratio: '5' },
    { confidence: '85', similarity: '50', margin: '5', ratio: '1' },
    { confidence: '85', similarity: '50', margin: '5', ratio: '101' },
  ])('範囲の外や空なら null (%o)', (fields) => {
    expect(criteriaOf(fields, criteria)).toBeNull();
  });
});

describe('CSV の列', () => {
  it('選んだ列は、選べる列の並びに揃える', () => {
    expect(toggleColumn(['品名', '受付番号'], '取引先', true)).toEqual([
      '受付番号',
      '取引先',
      '品名',
    ]);
    expect(toggleColumn(['受付番号', '取引先', '品名'], '取引先', false)).toEqual([
      '受付番号',
      '品名',
    ]);
  });

  it('選べる列には、今の出力の列がすべて入っている', () => {
    for (const column of [
      '受付番号',
      '取引先',
      '注文番号',
      '品番',
      '品名',
      '数量',
      '単位',
      '回答納期',
    ]) {
      expect(csvColumnChoices).toContain(column);
    }
  });
});

describe('取引先を足すフォーム', () => {
  const customers = [
    { id: 'c1', code: 'C001', name: '東山製作所', email: null, fax: null },
  ] as const;

  it('コードと名前が一覧と重なるかを調べる (前後の空白は除く)', () => {
    expect(
      customerDuplicatesOf(customers, { code: ' C001 ', name: '新町商事', email: '' }),
    ).toEqual({ code: true, name: false });
    expect(customerDuplicatesOf(customers, { code: 'K-1', name: '東山製作所', email: '' })).toEqual(
      {
        code: false,
        name: true,
      },
    );
  });

  it('コードの重なりは backend と同じ規則 (前後の空白を除き、大文字小文字を区別する)', () => {
    const listed = [{ id: 'c1', code: ' C001 ', name: '東山製作所', email: null, fax: null }];
    expect(customerDuplicatesOf(listed, { code: 'C001', name: '', email: '' }).code).toBe(true);
    expect(customerDuplicatesOf(listed, { code: 'c001', name: '', email: '' }).code).toBe(false);
  });

  it('足す取引先は ID を持たない (backend がコードで入れる)', () => {
    expect(newCustomerOf(customers, { code: 'c001', name: '新町商事', email: '' })).toEqual({
      code: 'c001',
      name: '新町商事',
      email: null,
      fax: null,
    });
  });

  it('コードと名前があり、重ならなければ取引先を作る (メールが空なら null)', () => {
    expect(newCustomerOf(customers, { code: ' K-1 ', name: ' 新町商事 ', email: '' })).toEqual({
      code: 'K-1',
      name: '新町商事',
      email: null,
      fax: null,
    });
  });

  it.each([
    ['コードが空', { code: ' ', name: '新町商事', email: '' }],
    ['名前が空', { code: 'K-1', name: '', email: '' }],
    ['コードが重なる', { code: 'C001', name: '新町商事', email: '' }],
    ['名前が重なる', { code: 'K-1', name: '東山製作所', email: '' }],
  ])('%s なら作らない (null)', (_label, fields) => {
    expect(newCustomerOf(customers, fields)).toBeNull();
  });
});

describe('在庫の取り込みの列の対応のフォーム', () => {
  const empty = { code: '', quantity: '', sheet: '', headerRow: '' };

  it('設定の値を欄の文字にし、無い値は空の欄にする', () => {
    expect(columnMapFieldsOf({})).toEqual(empty);
    expect(
      columnMapFieldsOf({ code: '品目', quantity: '棚卸数', sheet: '在庫', header_row: 3 }),
    ).toEqual({ code: '品目', quantity: '棚卸数', sheet: '在庫', headerRow: '3' });
  });

  it('空の欄は送らない (自動で探す)。前後の空白は除く', () => {
    expect(columnMapOf(empty)).toEqual({});
    expect(
      columnMapOf({ code: ' 品目 ', quantity: '棚卸数', sheet: '  ', headerRow: ' 3 ' }),
    ).toEqual({ code: '品目', quantity: '棚卸数', header_row: 3 });
  });

  it('見出しの行は 1 以上の整数だけ。それ以外は null (保存できない)', () => {
    for (const bad of ['0', '-1', '1.5', 'あ', '1e2']) {
      expect(columnMapOf({ ...empty, headerRow: bad })).toBeNull();
    }
    expect(columnMapOf({ ...empty, headerRow: '1' })).toEqual({ header_row: 1 });
  });
});
