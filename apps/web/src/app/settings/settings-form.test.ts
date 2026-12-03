import {
  customerDuplicatesOf,
  newCustomerOf,
  criteriaFieldsOf,
  criteriaOf,
  csvColumnChoices,
  toggleColumn,
} from './settings-form';

describe('確認の基準のフォーム', () => {
  const criteria = {
    extraction_confidence_min: 0.85,
    match_similarity_min: 0.5,
    quantity_ratio_max: 5,
  };

  it('割合を % にして入力欄に出す', () => {
    expect(criteriaFieldsOf(criteria)).toEqual({ confidence: '85', similarity: '50', ratio: '5' });
  });

  it('入力欄の値を割合に戻す', () => {
    expect(criteriaOf({ confidence: '90', similarity: '45', ratio: '3.5' })).toEqual({
      extraction_confidence_min: 0.9,
      match_similarity_min: 0.45,
      quantity_ratio_max: 3.5,
    });
  });

  it.each([
    { confidence: '', similarity: '50', ratio: '5' },
    { confidence: '101', similarity: '50', ratio: '5' },
    { confidence: '85', similarity: '-1', ratio: '5' },
    { confidence: '85.5', similarity: '50', ratio: '5' },
    { confidence: '85', similarity: '50', ratio: '1' },
    { confidence: '85', similarity: '50', ratio: '101' },
  ])('範囲の外や空なら null (%o)', (fields) => {
    expect(criteriaOf(fields)).toBeNull();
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

  it('コードと名前があり、重ならなければ取引先を作る (メールが空なら null)', () => {
    expect(
      newCustomerOf(customers, { code: ' K-1 ', name: ' 新町商事 ', email: '' }, 'c2'),
    ).toEqual({
      id: 'c2',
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
    expect(newCustomerOf(customers, fields, 'c2')).toBeNull();
  });
});
