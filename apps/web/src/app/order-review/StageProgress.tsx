import type { OrderSummary } from '../shared/data/data-source';
import type { AgentId } from '../shared/domain/agent-state';
import { stageProgress, type StageState } from '../shared/domain/review-detail';
import { agentLabels } from '../shared/ui/agent-labels';
import { crewSprites } from '../../assets/office/crew-sprites';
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

/** 顔の窓の幅 (px)。StageProgress.css の .stage-progress-face の内側の幅 (枠を除く) と同じ値 */
const faceWindowWidth = 42;

/** 係のドット絵の顔 (等倍の絵を上へずらし、目と口を窓から見せる)。飾りで、状態は文字とチップで伝える */
function StageFace({ agent }: { agent: AgentId }) {
  const sprite = crewSprites[agent];
  return (
    <span className="stage-progress-face">
      <img
        src={sprite.src}
        alt=""
        width={sprite.width}
        height={sprite.height}
        style={{
          marginBlockStart: -sprite.faceTop,
          marginInlineStart: -Math.ceil((sprite.width - faceWindowWidth) / 2),
        }}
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
