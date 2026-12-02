import { orderSummary } from '../../../test/order-summary';
import { agentIds, deriveAgentStates, deriveManagerState, type AgentState } from './agent-state';

const now = Temporal.Instant.from('2026-12-02T01:00:00Z');

function stateOf(states: readonly AgentState[], agent: AgentState['agent']): AgentState {
  const state = states.find((s) => s.agent === agent);
  if (!state) throw new Error(`${agent} が無い`);
  return state;
}

describe('deriveAgentStates', () => {
  it('5 つの係を、受付・読取・照合・在庫・回答の順に返す', () => {
    expect(deriveAgentStates([], now).map((s) => s.agent)).toEqual(agentIds);
  });

  it('注文がなければ、どの係も待機', () => {
    expect(deriveAgentStates([], now).map((s) => s.status)).toEqual([
      'idle',
      'idle',
      'idle',
      'idle',
      'idle',
    ]);
  });

  it('その段階に processing の注文があれば作業中', () => {
    const states = deriveAgentStates(
      [orderSummary({ id: 'a', stage: 'extraction', status: 'processing' })],
      now,
    );
    expect(stateOf(states, 'extraction').status).toBe('working');
  });

  it('needs_review が 1 件でもあれば、processing があっても確認待ち', () => {
    const states = deriveAgentStates(
      [
        orderSummary({ id: 'a', stage: 'matching', status: 'processing' }),
        orderSummary({ id: 'b', stage: 'matching', status: 'needs_review' }),
      ],
      now,
    );
    expect(stateOf(states, 'matching').status).toBe('waiting');
  });

  it('queued と failed は進行中に数えない', () => {
    const states = deriveAgentStates(
      [
        orderSummary({ id: 'a', stage: 'intake', status: 'queued' }),
        orderSummary({ id: 'b', stage: 'intake', status: 'failed' }),
      ],
      now,
    );
    expect(stateOf(states, 'intake').status).toBe('idle');
    expect(stateOf(states, 'intake').orders).toEqual([]);
  });

  describe('完了 (直近 10 分以内に、その段階を終えた注文がある)', () => {
    // 段階を終えた時刻はデータに無いので、次の段階にいる注文の updatedAt で見る
    it('次の段階にいる注文の updatedAt がちょうど 10 分前なら完了', () => {
      const states = deriveAgentStates(
        [
          orderSummary({
            id: 'a',
            stage: 'reply',
            status: 'queued',
            updatedAt: '2026-12-02T00:50:00Z',
          }),
        ],
        now,
      );
      expect(stateOf(states, 'allocation').status).toBe('done');
      expect(stateOf(states, 'allocation').recentlyFinished?.id).toBe('a');
    });

    it('10 分を 1 秒でも超えたら待機', () => {
      const states = deriveAgentStates(
        [
          orderSummary({
            id: 'a',
            stage: 'reply',
            status: 'queued',
            updatedAt: '2026-12-02T00:49:59Z',
          }),
        ],
        now,
      );
      expect(stateOf(states, 'allocation').status).toBe('idle');
    });

    it('回答係は、全段階を終えた注文 (stage が done) で完了になる', () => {
      const states = deriveAgentStates(
        [
          orderSummary({
            id: 'a',
            stage: 'done',
            status: 'awaiting_approval',
            updatedAt: '2026-12-02T00:58:00Z',
          }),
        ],
        now,
      );
      expect(stateOf(states, 'reply').status).toBe('done');
    });

    it('作業中・確認待ちは完了より優先する', () => {
      const states = deriveAgentStates(
        [
          orderSummary({ id: 'a', stage: 'extraction', status: 'processing' }),
          orderSummary({
            id: 'b',
            stage: 'matching',
            status: 'queued',
            updatedAt: '2026-12-02T00:59:00Z',
          }),
        ],
        now,
      );
      expect(stateOf(states, 'extraction').status).toBe('working');
    });
  });

  describe('吹き出しの注文 (主な作業 1 件と、ほか N 件)', () => {
    const summaries = [
      orderSummary({
        id: 'p-new',
        receiptNo: 1050,
        stage: 'matching',
        status: 'processing',
        updatedAt: '2026-12-02T00:55:00Z',
      }),
      orderSummary({
        id: 'r-new',
        receiptNo: 1049,
        stage: 'matching',
        status: 'needs_review',
        updatedAt: '2026-12-02T00:40:00Z',
      }),
      orderSummary({
        id: 'r-old',
        receiptNo: 1042,
        stage: 'matching',
        status: 'needs_review',
        updatedAt: '2026-12-02T00:30:00Z',
      }),
    ];

    it('needs_review を processing より先にし、同じなら待ち時間の長い (updatedAt の古い) 順にする', () => {
      const matching = stateOf(deriveAgentStates(summaries, now), 'matching');
      expect(matching.primary?.id).toBe('r-old');
      expect(matching.orders.map((o) => o.id)).toEqual(['r-old', 'r-new', 'p-new']);
    });

    it('ほかの件数は、進行中の注文の数から主な作業の 1 件を引いた数', () => {
      expect(stateOf(deriveAgentStates(summaries, now), 'matching').others).toBe(2);
      expect(stateOf(deriveAgentStates([], now), 'matching').others).toBe(0);
    });

    it('同じ入力なら、並び順が違っても同じ状態になる', () => {
      const a = deriveAgentStates(summaries, now);
      const b = deriveAgentStates([...summaries].reverse(), now);
      expect(b).toEqual(a);
      expect(deriveAgentStates(summaries, now)).toEqual(a);
    });
  });
});

describe('deriveManagerState', () => {
  it('needs_review と awaiting_approval の件数を数える', () => {
    const manager = deriveManagerState([
      orderSummary({ id: 'a', stage: 'matching', status: 'needs_review' }),
      orderSummary({ id: 'b', stage: 'done', status: 'awaiting_approval' }),
      orderSummary({ id: 'c', stage: 'done', status: 'awaiting_approval' }),
      orderSummary({ id: 'd', stage: 'done', status: 'confirmed' }),
    ]);
    expect(manager).toEqual({ needsReview: 1, awaitingApproval: 2 });
  });
});
