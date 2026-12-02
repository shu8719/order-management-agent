import type { CSSProperties } from 'react';
import type { OrderSummary } from '../shared/data/data-source';
import { stageProgress, type StageState } from '../shared/domain/review-detail';
import { agentLabels } from '../shared/ui/agent-labels';
import { Character, type CharacterMood } from '../shared/ui/Character';
import './StageProgress.css';

const stateLabels: Record<StageState, string> = {
  done: '終わった',
  stopped: '止まっている',
  working: '作業中',
  failed: '失敗',
  pending: 'まだ',
};

const moods: Record<StageState, CharacterMood> = {
  done: 'happy',
  stopped: 'worried',
  working: 'normal',
  failed: 'worried',
  pending: 'normal',
};

interface StageProgressProps {
  stage: OrderSummary['stage'];
  status: OrderSummary['status'];
}

/**
 * 段階の進み具合。係の顔の丸いアイコンと名前を矢印でつなぐ。終わった=緑の輪、止まっている=橙の輪と外光、
 * まだ=薄く。色だけに頼らず、状態の文字 (「：終わった」など) を読み上げに持たせる。
 */
export function StageProgress({ stage, status }: StageProgressProps) {
  return (
    <ol className="stage-progress" aria-label="段階の進み具合">
      {stageProgress(stage, status).map(({ stage: agent, state }) => (
        <li
          key={agent}
          className="stage-progress-item"
          data-state={state}
          style={{ '--agent-color': `var(--s-color-agent-${agent})` } as CSSProperties}
        >
          <span className="stage-progress-face" aria-hidden="true">
            <Character kind="worker" mood={moods[state]} crop="face" />
          </span>
          <span className="stage-progress-name">
            {agentLabels[agent].name}
            <span className="visually-hidden">：{stateLabels[state]}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
