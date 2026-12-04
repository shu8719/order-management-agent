import type { OrderSummary } from '../shared/data/data-source';
import type { AgentId } from '../shared/domain/agent-state';
import { stageProgress, type StageState } from '../shared/domain/review-detail';
import { agentLabels } from '../shared/ui/agent-labels';
import { crewPortraits } from '../../assets/office/crew-sprites';
import './StageProgress.css';

const stateLabels: Record<StageState, string> = {
  done: '終わった',
  stopped: '止まっている',
  working: '作業中',
  failed: '失敗',
  pending: 'まだ',
};

interface StageProgressProps {
  stage: OrderSummary['stage'];
  status: OrderSummary['status'];
}

/** 係の正面向きの絵 (等倍の絵を layout.json の faceTop・faceLeft だけずらし、頭を 42×36 の窓から見せる)。飾りで、状態は文字とチップで伝える */
function StageFace({ agent }: { agent: AgentId }) {
  const portrait = crewPortraits[agent];
  return (
    <span className="stage-progress-face">
      <img
        src={portrait.src}
        alt=""
        width={portrait.width}
        height={portrait.height}
        style={{ marginBlockStart: -portrait.faceTop, marginInlineStart: -portrait.faceLeft }}
      />
    </span>
  );
}

/**
 * 段階の進み具合。係のドット絵の顔と名前を矢印でつなぐ。終わった=緑の枠、止まっている=橙の枠と外光、
 * まだ=薄く。色だけに頼らず、状態の文字 (「：終わった」など) を読み上げに持たせる。
 */
export function StageProgress({ stage, status }: StageProgressProps) {
  return (
    <ol className="stage-progress" aria-label="段階の進み具合">
      {stageProgress(stage, status).map(({ stage: agent, state }) => (
        <li key={agent} className="stage-progress-item" data-state={state}>
          <StageFace agent={agent} />
          <span className="stage-progress-name">
            {agentLabels[agent].name}
            <span className="visually-hidden">：{stateLabels[state]}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
