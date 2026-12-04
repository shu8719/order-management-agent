import type { AgentStatus } from '../domain/agent-state';
import { agentStatusLabels } from './agent-labels';
import './StateChip.css';

// 状態ごとの飾りのアイコン (12 × 12)。色だけに頼らず、形でも見分けられるようにする
const icons: Record<AgentStatus, React.ReactNode> = {
  working: (
    <>
      <circle cx="2" cy="6" r="1.5" stroke="none" />
      <circle cx="6" cy="6" r="1.5" stroke="none" />
      <circle cx="10" cy="6" r="1.5" stroke="none" />
    </>
  ),
  waiting: <path d="M6 1.5v5.5M6 10v.5" fill="none" strokeWidth="2.2" strokeLinecap="round" />,
  done: (
    <path
      d="M2 6.5l2.5 2.5L10 3"
      fill="none"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  ),
  idle: <path d="M2.5 6h7" fill="none" strokeWidth="2.2" strokeLinecap="round" />,
};

interface StateChipProps {
  status: AgentStatus;
  /** aria-describedby から指すための id */
  id?: string;
}

/** 係の状態の札。作業中=点 3 つ、確認待ち=「!」、完了=チェック、待機=横線のアイコンと、状態の文字。 */
export function StateChip({ status, id }: StateChipProps) {
  return (
    <span id={id} className="state-chip" data-status={status}>
      <svg
        className="state-chip-icon"
        viewBox="0 0 12 12"
        width="12"
        height="12"
        aria-hidden="true"
        focusable="false"
      >
        {icons[status]}
      </svg>
      {agentStatusLabels[status]}
    </span>
  );
}
