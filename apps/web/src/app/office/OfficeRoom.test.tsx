import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { agentIds, type AgentState, type AgentStatus } from '../shared/domain/agent-state';
import type { DeskView } from './office-view';
import { OfficeRoom } from './OfficeRoom';

function agentState(
  agent: AgentState['agent'],
  status: AgentStatus,
  overrides: Partial<AgentState> = {},
): AgentState {
  return {
    agent,
    status,
    orders: [],
    primary: null,
    others: 0,
    recentlyFinished: null,
    ...overrides,
  };
}

const manager: DeskView = {
  name: '課長（あなた）',
  role: '最後に確認して承認',
  status: 'idle',
  text: '確認待ちの注文はありません',
  others: 0,
};

function renderRoom(props: Partial<Parameters<typeof OfficeRoom>[0]> = {}) {
  const agents = agentIds.map((agent) =>
    agent === 'matching'
      ? agentState(agent, 'waiting', {
          primary: orderSummary({
            id: 'o1',
            receiptNo: 1042,
            stage: 'matching',
            status: 'needs_review',
            reviewReason: '品番の候補が2件',
          }),
        })
      : agentState(agent, 'idle'),
  );
  const onSelectAgent = vi.fn();
  const onSelectManager = vi.fn();
  render(
    <OfficeRoom
      agents={agents}
      manager={manager}
      onSelectAgent={onSelectAgent}
      onSelectManager={onSelectManager}
      summaries={[]}
      dark={false}
      {...props}
    />,
  );
  return { agents, onSelectAgent, onSelectManager };
}

describe('OfficeRoom', () => {
  beforeEach(() => localStorage.clear());

  it('受付番号が 5 桁 (6 文字の札) になると、札は小さい字の「compact」になる', () => {
    const waiting = agentState('matching', 'waiting', {
      primary: orderSummary({
        id: 'o9',
        receiptNo: 10000,
        stage: 'matching',
        status: 'needs_review',
      }),
    });
    renderRoom({
      agents: agentIds.map((agent) => (agent === 'matching' ? waiting : agentState(agent, 'idle'))),
      summaries: [waiting.primary!],
    });
    const tag = document.querySelector('.room-paper-tag');
    expect(tag).toHaveTextContent('#10000');
    expect(tag).toHaveAttribute('data-compact', 'true');
  });

  it('係の状態のリストに、6 人を 受付係・読取係・照合係・在庫係・回答係・課長 の順に並べる', () => {
    renderRoom();
    const items = within(screen.getByRole('list', { name: '係の状態' })).getAllByRole('listitem');
    const names = ['受付係', '読取係', '照合係', '在庫係', '回答係', '課長（あなた）'];
    expect(items).toHaveLength(6);
    items.forEach((item, index) => {
      expect(within(item).getByRole('button')).toHaveAccessibleName(names[index]!);
    });
  });

  it('各項目で、係名・状態の文字・ひとことが読める', () => {
    renderRoom();
    const matcher = screen.getAllByRole('listitem')[2]!;
    expect(matcher).toHaveTextContent('照合係');
    expect(within(matcher).getByText('確認待ち')).toBeInTheDocument();
    expect(matcher).toHaveTextContent('#1042 品番の候補が2件');
    const reception = screen.getAllByRole('listitem')[0]!;
    expect(within(reception).getByText('待機')).toBeInTheDocument();
    expect(reception).toHaveTextContent('次の注文を待っています');
  });

  it('係名のボタンは、状態の文字とひとことを説明として持つ (Tab で読み上げられる)', () => {
    renderRoom();
    expect(screen.getByRole('button', { name: '照合係' })).toHaveAccessibleDescription(
      '確認待ち #1042 品番の候補が2件',
    );
  });

  it('複数の注文を持つ係に「ほかN件」を出す', () => {
    renderRoom({
      agents: agentIds.map((agent) =>
        agentState(agent, 'working', {
          others: agent === 'extraction' ? 2 : 0,
          primary: orderSummary({ id: `o-${agent}`, stage: agent, progressText: '作業中' }),
        }),
      ),
    });
    expect(screen.getAllByRole('listitem')[1]).toHaveTextContent('ほか2件');
    expect(screen.getAllByRole('listitem')[0]).not.toHaveTextContent('ほか');
  });

  it('係名のボタンで onSelectAgent にその係の状態を渡し、課長のボタンで onSelectManager を呼ぶ', async () => {
    const user = userEvent.setup();
    const { agents, onSelectAgent, onSelectManager } = renderRoom();
    await user.click(screen.getByRole('button', { name: '照合係' }));
    expect(onSelectAgent).toHaveBeenCalledWith(agents[2]);
    await user.click(screen.getByRole('button', { name: '課長（あなた）' }));
    expect(onSelectManager).toHaveBeenCalledTimes(1);
  });

  it('部屋の絵とキャラの絵は飾りで、昼夜は dark で切り替わる (奥と手前の両方)', () => {
    const idle = agentIds.map((agent) => agentState(agent, 'idle'));
    const { unmount } = render(
      <OfficeRoom
        agents={idle}
        manager={manager}
        onSelectAgent={vi.fn()}
        onSelectManager={vi.fn()}
        summaries={[]}
        dark
      />,
    );
    const images = screen.getAllByRole('presentation');
    expect(images.length).toBeGreaterThanOrEqual(8);
    expect(images.every((image) => image.getAttribute('alt') === '')).toBe(true);
    const sources = images.map((image) => image.getAttribute('src') ?? '');
    expect(sources.some((src) => src.includes('room-back-night'))).toBe(true);
    expect(sources.some((src) => src.includes('room-front-night'))).toBe(true);
    expect(sources.some((src) => /room-(back|front)-day/.test(src))).toBe(false);
    unmount();
    renderRoom();
    const day = screen.getAllByRole('presentation').map((image) => image.getAttribute('src') ?? '');
    expect(day.some((src) => src.includes('room-back-day'))).toBe(true);
    expect(day.some((src) => src.includes('room-front-day'))).toBe(true);
    expect(day.some((src) => /room-(back|front)-night/.test(src))).toBe(false);
  });

  it('重なりの順: 奥 → 人 → 手前 → 紙 → 吹き出し → 「動きを止める」(DOM の順)', () => {
    const waiting = agentState('matching', 'waiting', {
      primary: orderSummary({
        id: 'o1',
        receiptNo: 1042,
        stage: 'matching',
        status: 'needs_review',
      }),
    });
    const { container } = render(
      <OfficeRoom
        agents={agentIds.map((agent) =>
          agent === 'matching' ? waiting : agentState(agent, 'idle'),
        )}
        manager={manager}
        onSelectAgent={vi.fn()}
        onSelectManager={vi.fn()}
        summaries={[waiting.primary!]}
        dark={false}
      />,
    );
    const q = (selector: string) => container.querySelector(selector)!;
    const order = [
      q('.room-back'),
      q('.room-sprite'),
      q('.room-front'),
      q('.room-papers'),
      q('.crew-list'),
      q('.room-pause'),
    ];
    order.slice(1).forEach((node, index) => {
      expect(
        order[index]!.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING,
        `${index + 1} 番目`,
      ).toBeTruthy();
    });
    // 6 人ぶんの座った姿が、手前の層より先に並ぶ
    const sprites = container.querySelectorAll('.room-sprite');
    expect(sprites).toHaveLength(6);
    expect(
      sprites[5]!.compareDocumentPosition(q('.room-front')) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('bubbles below the crew point up: 在庫係・回答係・課長は人の下で、しっぽが上を向く。ほかは下向き', () => {
    renderRoom();
    const items = screen.getAllByRole('listitem');
    const tails = items.map((item) => item.getAttribute('data-tail'));
    expect(tails).toEqual(['down', 'down', 'down', 'up', 'up', 'up']);
  });

  it('steps: 吹き出しごとに 1〜6 の番号があり、リストの順と合う。番号は飾りで、読み上げは係名だけ', () => {
    renderRoom();
    const items = screen.getAllByRole('listitem');
    const numbers = items.map((item) => item.querySelector('.crew-step'));
    expect(numbers.map((n) => n?.textContent)).toEqual(['1', '2', '3', '4', '5', '6']);
    for (const n of numbers) expect(n).toHaveAttribute('aria-hidden', 'true');
    // 番号は係名のボタンの名前に入らない (二重に読まれない)
    expect(screen.getByRole('button', { name: /^受付係$/ })).toBeInTheDocument();
  });

  it('portraits face the viewer: カードの顔は正面向きの絵 (6 人とも)', () => {
    renderRoom();
    const faces = screen
      .getAllByRole('listitem')
      .map((item) => item.querySelector('.crew-avatar')?.getAttribute('src') ?? '');
    expect(faces).toHaveLength(6);
    for (const [index, id] of [
      'intake',
      'extraction',
      'matching',
      'allocation',
      'reply',
      'manager',
    ].entries()) {
      expect(faces[index]).toContain(`crew-${id}-portrait`);
    }
  });

  it('座った姿は 2 コマの絵を、その場で切り替えて使う (動かさない)', () => {
    renderRoom();
    const seats = [...document.querySelectorAll<HTMLImageElement>('.room-sprite')];
    expect(seats).toHaveLength(6);
    for (const seat of seats) {
      expect(seat.getAttribute('src')).toContain('-seat');
      expect(seat).toHaveAttribute('width', '64');
      expect(seat).toHaveAttribute('height', '128');
    }
  });

  it('作業中のキャラだけがタイピングし、確認待ちの係に「!」が出る。「動きを止める」でループが止まる', async () => {
    const user = userEvent.setup();
    const states: AgentStatus[] = ['working', 'idle', 'waiting', 'done', 'idle'];
    const { container } = render(
      <OfficeRoom
        agents={agentIds.map((agent, index) => agentState(agent, states[index]!))}
        manager={manager}
        onSelectAgent={vi.fn()}
        onSelectManager={vi.fn()}
        summaries={[]}
        dark={false}
      />,
    );
    expect(container.querySelectorAll('[data-typing]')).toHaveLength(1);
    expect(container.querySelectorAll('[data-alert]')).toHaveLength(1);
    expect(container.querySelector('[data-paused="true"]')).toBeNull();
    await user.click(screen.getByRole('button', { name: '動きを止める' }));
    expect(container.querySelectorAll('[data-typing]')).toHaveLength(0);
    expect(container.querySelectorAll('[data-alert]')).toHaveLength(1);
    expect(container.querySelector('[data-paused="true"]')).not.toBeNull();
  });

  it('「動きを止める」は II の印だけを見せ、名前は読み上げ用に持つ', () => {
    render(
      <OfficeRoom
        agents={agentIds.map((agent) => agentState(agent, 'idle'))}
        manager={manager}
        onSelectAgent={vi.fn()}
        onSelectManager={vi.fn()}
        summaries={[]}
        dark={false}
      />,
    );
    const pause = screen.getByRole('button', { name: '動きを止める' });
    expect(pause).toHaveTextContent(/^$/);
    expect(pause.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });
});
