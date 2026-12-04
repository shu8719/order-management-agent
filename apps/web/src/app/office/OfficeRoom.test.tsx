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

  it('部屋の絵とキャラの絵は飾りで、昼夜は dark で切り替わる', () => {
    const { unmount } = render(
      <OfficeRoom
        agents={agentIds.map((agent) => agentState(agent, 'idle'))}
        manager={manager}
        onSelectAgent={vi.fn()}
        onSelectManager={vi.fn()}
        summaries={[]}
        dark
      />,
    );
    const images = screen.getAllByRole('presentation');
    expect(images.length).toBeGreaterThanOrEqual(7);
    expect(images.every((image) => image.getAttribute('alt') === '')).toBe(true);
    expect(images.some((image) => image.getAttribute('src')?.includes('room-night'))).toBe(true);
    expect(images.some((image) => image.getAttribute('src')?.includes('room-day'))).toBe(false);
    unmount();
    renderRoom();
    const day = screen.getAllByRole('presentation').map((image) => image.getAttribute('src'));
    expect(day.some((src) => src?.includes('room-day'))).toBe(true);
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
});
