import { useId, type CSSProperties } from 'react';
import type { AgentId } from '../shared/domain/agent-state';
import { agentLabels } from '../shared/ui/agent-labels';
import { Character } from '../shared/ui/Character';
import './ReviewSpeech.css';

interface ReviewSpeechProps {
  agent: AgentId;
  /** せりふ (止まった理由の 1 つ目を 2 文まで) */
  speech: string;
}

/** 止まった係が、止まった理由を話す (キャラクターの上半身と吹き出し)。吹き出しの上に「{係名}より」。 */
export function ReviewSpeech({ agent, speech }: ReviewSpeechProps) {
  const captionId = useId();
  const { name } = agentLabels[agent];
  return (
    <figure
      className="review-speech"
      aria-labelledby={captionId}
      style={{ '--agent-color': `var(--s-color-agent-${agent})` } as CSSProperties}
    >
      <span className="review-speech-character" aria-hidden="true">
        <Character kind="worker" mood="worried" crop="bust" />
      </span>
      <div className="review-speech-bubble">
        <figcaption id={captionId} className="review-speech-from">
          {name}より
        </figcaption>
        <p className="review-speech-text">{speech}</p>
      </div>
    </figure>
  );
}
