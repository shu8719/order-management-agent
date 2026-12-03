import { allocationRan, lineIssue, speechOf, stageProgress } from './review-detail';

describe('stageProgress (段階の進み具合)', () => {
  it('止まっている段階より前は終わった、後はまだ', () => {
    expect(stageProgress('matching', 'needs_review')).toEqual([
      { stage: 'intake', state: 'done' },
      { stage: 'extraction', state: 'done' },
      { stage: 'matching', state: 'stopped' },
      { stage: 'allocation', state: 'pending' },
      { stage: 'reply', state: 'pending' },
    ]);
  });

  it('作業中・順番待ちの段階は working', () => {
    expect(stageProgress('reply', 'processing').at(-1)).toEqual({
      stage: 'reply',
      state: 'working',
    });
    expect(stageProgress('intake', 'queued')[0]).toEqual({ stage: 'intake', state: 'working' });
  });

  it('失敗した段階は failed', () => {
    expect(stageProgress('extraction', 'failed')[1]).toEqual({
      stage: 'extraction',
      state: 'failed',
    });
  });

  it('最終承認待ちと確定は、すべての段階が終わった', () => {
    for (const status of ['awaiting_approval', 'confirmed'] as const) {
      expect(stageProgress('done', status).every((s) => s.state === 'done')).toBe(true);
    }
  });

  it('差し戻しは、差し戻した段階で止まる', () => {
    expect(stageProgress('matching', 'rejected')[2]).toEqual({
      stage: 'matching',
      state: 'stopped',
    });
  });
});

describe('speechOf (係のせりふ)', () => {
  it('理由が無ければ、せりふは無い', () => {
    expect(speechOf([])).toEqual({ speech: null, rest: [] });
  });

  it('1 つ目の理由をせりふにし、2 文までにする', () => {
    expect(
      speechOf(['品番欄が空欄でした。品名から2件に絞りました。1つ目をおすすめします。']),
    ).toEqual({ speech: '品番欄が空欄でした。品名から2件に絞りました。', rest: [] });
  });

  it('理由が複数あるときは、1 つ目だけをせりふにし、残りを返す', () => {
    expect(speechOf(['在庫が足りません。', '3行目の確信度が低いです。'])).toEqual({
      speech: '在庫が足りません。',
      rest: ['3行目の確信度が低いです。'],
    });
  });

  it('句点で終わらない文もそのまま 1 文として扱う', () => {
    expect(speechOf(['品番の候補が2件'])).toEqual({ speech: '品番の候補が2件', rest: [] });
  });
});

describe('lineIssue (確認が必要な明細)', () => {
  const line = {
    product_id: 'p1',
    quantity: 100,
    allocated_quantity: 100,
    stock: null,
    confidence: { quantity: 0.99, product: 0.95 },
  };
  const stock = { on_hand: 30, as_of: '2026-12-03T00:00:00Z', provisional_others: 0, incoming: [] };

  it('問題なければ null', () => {
    expect(lineIssue(line)).toBeNull();
  });

  it('品番が決まっていなければ unmatched', () => {
    expect(lineIssue({ ...line, product_id: null })).toBe('unmatched');
  });

  it('引当が数量に足りなければ shortage', () => {
    expect(lineIssue({ ...line, allocated_quantity: 40 })).toBe('shortage');
  });

  it('在庫係が 1 つも引き当てなかった在庫品 (引当が無く在庫の行がある) は、在庫係のあとなら shortage', () => {
    const unallocated = { ...line, allocated_quantity: null, stock };
    expect(lineIssue(unallocated, true)).toBe('shortage');
    // 在庫係がまだ (照合で止まっているなど) なら、足りないとは言わない
    expect(lineIssue(unallocated, false)).toBeNull();
    // 在庫の行が無い品目 (受注生産品など) は、引当が無くても足りないとは言わない
    expect(lineIssue({ ...line, allocated_quantity: null }, true)).toBeNull();
  });

  it('確信度が 0.8 未満の項目があれば low-confidence', () => {
    expect(lineIssue({ ...line, confidence: { quantity: 0.62 } })).toBe('low-confidence');
  });
});

describe('allocationRan (在庫係が引当を済ませたか)', () => {
  it.each([
    ['allocation', 'needs_review', true],
    ['reply', 'processing', true],
    ['done', 'awaiting_approval', true],
    ['done', 'confirmed', true],
    ['allocation', 'processing', false],
    ['matching', 'needs_review', false],
  ] as const)('%s・%s なら %s', (stage, status, ran) => {
    expect(allocationRan({ stage, status })).toBe(ran);
  });
});
