import { lineIssue, needsReplyDate, speechOf, stageProgress } from './review-detail';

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
    allocation_outcome: 'allocated' as const,
    confidence: { quantity: 0.99, product: 0.95 },
  };

  it('問題なければ null', () => {
    expect(lineIssue(line, 'needs_review')).toBeNull();
  });

  it('品番が決まっていなければ unmatched', () => {
    expect(lineIssue({ ...line, product_id: null }, 'needs_review')).toBe('unmatched');
  });

  it.each(['needs_review', 'awaiting_approval'] as const)(
    '在庫係の結果が short なら、確認できる注文 (%s) では shortage',
    (status) => {
      expect(lineIssue({ ...line, allocation_outcome: 'short' }, status)).toBe('shortage');
    },
  );

  it.each(['rejected', 'confirmed', 'processing'] as const)(
    '確認できない注文 (%s) では、short でも shortage にしない',
    (status) => {
      expect(lineIssue({ ...line, allocation_outcome: 'short' }, status)).toBeNull();
    },
  );

  it('引当の数からは推し量らない (結果が short でなければ、引当が無くても shortage にしない)', () => {
    const unallocated = { ...line, allocated_quantity: null };
    expect(lineIssue({ ...unallocated, allocation_outcome: null }, 'needs_review')).toBeNull();
    expect(
      lineIssue({ ...unallocated, allocation_outcome: 'too_late' }, 'needs_review'),
    ).toBeNull();
  });

  it('確信度が 0.8 未満の項目があれば low-confidence', () => {
    expect(lineIssue({ ...line, confidence: { quantity: 0.62 } }, 'needs_review')).toBe(
      'low-confidence',
    );
  });
});

describe('needsReplyDate (回答納期を人が決める明細)', () => {
  it.each([
    ['short', true],
    ['no_inventory_info', true],
    ['too_late', true],
    ['no_lead_time', true],
    ['allocated', false],
    ['make_to_order', false],
    ['no_product', false],
    [null, false],
  ] as const)('在庫係の結果が %s なら %s', (outcome, expected) => {
    expect(needsReplyDate({ allocation_outcome: outcome })).toBe(expected);
  });
});
