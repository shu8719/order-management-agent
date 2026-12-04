import { render, screen } from '@testing-library/react';
import type { AgentStatus } from '../domain/agent-state';
import { agentStatusLabels } from './agent-labels';
import { StateChip } from './StateChip';

const statuses: AgentStatus[] = ['working', 'waiting', 'done', 'idle'];

describe('StateChip', () => {
  it.each(statuses)('%s の状態を文字で出し、飾りのアイコンを添える', (status) => {
    const { container } = render(<StateChip status={status} />);
    expect(screen.getByText(agentStatusLabels[status])).toBeInTheDocument();
    const icon = container.querySelector('svg');
    expect(icon).toHaveAttribute('aria-hidden', 'true');
  });

  it('状態ごとにアイコンの形が違う (色だけに頼らない)', () => {
    const shapes = statuses.map((status) => {
      const { container, unmount } = render(<StateChip status={status} />);
      const shape = container.querySelector('svg')?.innerHTML;
      unmount();
      return shape;
    });
    expect(new Set(shapes).size).toBe(statuses.length);
  });
});
