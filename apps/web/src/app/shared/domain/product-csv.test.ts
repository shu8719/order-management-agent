import { mergeProducts, parseProductCsv, productInputOf } from './product-csv';

describe('parseProductCsv (品番マスタの CSV)', () => {
  it('見出しの行に従って、品番・品名・単位・単価・種類・製作日数を読む', () => {
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      'HB-M8-30,六角ボルト M8×30 半ねじ,本,18,在庫品,',
      'CB-100,特注ブラケット,個,2400,受注生産品,14',
    ].join('\n');
    expect(parseProductCsv(csv)).toEqual({
      products: [
        {
          rowNo: 2,
          code: 'HB-M8-30',
          name: '六角ボルト M8×30 半ねじ',
          unit: '本',
          unitPrice: 18,
          kind: 'stock',
          leadTimeDays: null,
        },
        {
          rowNo: 3,
          code: 'CB-100',
          name: '特注ブラケット',
          unit: '個',
          unitPrice: 2400,
          kind: 'make_to_order',
          leadTimeDays: 14,
        },
      ],
      errors: [],
    });
  });

  it('Windows の改行と、前後の空白・空行を許す', () => {
    const csv = '品番,品名,単位,単価,種類,製作日数\r\n HN-M8 , 六角ナット M8 ,個,6,在庫品,\r\n\r\n';
    expect(parseProductCsv(csv).products).toHaveLength(1);
  });

  it('読めない行は、行番号と理由を返し、読めた行だけを登録の候補にする', () => {
    const csv = [
      '品番,品名,単位,単価,種類,製作日数',
      ',名前だけ,個,1,在庫品,',
      'X-1,単価が数でない,個,abc,在庫品,',
      'X-2,種類が違う,個,1,特売品,',
      'X-3,正しい行,個,1,在庫品,',
    ].join('\n');
    const result = parseProductCsv(csv);
    expect(result.products.map((p) => p.code)).toEqual(['X-3']);
    expect(result.errors).toEqual([
      { rowNo: 2, reason: '品番がありません' },
      { rowNo: 3, reason: '単価が数ではありません' },
      { rowNo: 4, reason: '種類は「在庫品」か「受注生産品」にしてください' },
    ]);
  });

  it('見出しの行が違えば、全体を読めない', () => {
    expect(parseProductCsv('a,b,c\n1,2,3').errors).toEqual([
      { rowNo: 1, reason: '見出しの行は「品番,品名,単位,単価,種類,製作日数」にしてください' },
    ]);
  });
});

describe('mergeProducts (CSV の行を品番マスタに重ねる)', () => {
  const current = [
    {
      id: 'p1',
      code: 'A-1',
      name: '旧名',
      unit: '個',
      unit_price: 1,
      kind: 'stock' as const,
      lead_time_days: null,
    },
    {
      id: 'p2',
      code: 'B-2',
      name: '残る',
      unit: '個',
      unit_price: 2,
      kind: 'stock' as const,
      lead_time_days: null,
    },
  ];

  it('同じ品番は ID を保ったまま上書きし、送らなかった品番は残し、新しい品番は後ろに足す', () => {
    const rows = [
      {
        code: 'A-1',
        name: '新名',
        unit: '本',
        unit_price: 5,
        kind: 'stock' as const,
        lead_time_days: null,
      },
      {
        code: 'C-3',
        name: '新品',
        unit: '個',
        unit_price: null,
        kind: 'make_to_order' as const,
        lead_time_days: 7,
      },
    ];
    expect(mergeProducts(current, rows)).toEqual([
      { id: 'p1', ...rows[0] },
      current[1],
      { id: 'product-C-3', ...rows[1] },
    ]);
  });
});

describe('productInputOf (CSV の行を登録する品番にする)', () => {
  it('行番号を落とし、API の項目名にする', () => {
    expect(
      productInputOf({
        rowNo: 2,
        code: 'C-3',
        name: '新品',
        unit: '個',
        unitPrice: null,
        kind: 'make_to_order',
        leadTimeDays: 7,
      }),
    ).toEqual({
      code: 'C-3',
      name: '新品',
      unit: '個',
      unit_price: null,
      kind: 'make_to_order',
      lead_time_days: 7,
    });
  });
});
