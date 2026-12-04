import { useId, type CSSProperties } from 'react';
import type { AgentId } from '../shared/domain/agent-state';
import { agentLabels } from '../shared/ui/agent-labels';
import { crewSprites } from '../../assets/office/crew-sprites';
import './ReviewSpeech.css';

interface ReviewSpeechProps {
  agent: AgentId;
  /** せりふ (止まった理由の 1 つ目を 2 文まで) */
  speech: string;
}

/** 止まった係が、止まった理由を話す (係のドット絵と吹き出し)。吹き出しの上に「{係名}より」。 */
export function ReviewSpeech({ agent, speech }: ReviewSpeechProps) {
  const captionId = useId();
  const { name } = agentLabels[agent];
  const sprite = crewSprites[agent];
  return (
    <figure
      className="review-speech"
      aria-labelledby={captionId}
      style={{ '--agent-color': `var(--s-color-agent-${agent})` } as CSSProperties}
    >
      <img
        className="review-speech-character"
        src={sprite.src}
        alt=""
        width={sprite.width}
        height={sprite.height}
      />
      <div className="review-speech-bubble">
        <figcaption id={captionId} className="review-speech-from">
          {name}より
        </figcaption>
        <p className="review-speech-text">{speech}</p>
      </div>
    </figure>
  );
}
