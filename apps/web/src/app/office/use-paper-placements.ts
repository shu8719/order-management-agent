import { useReducedMotion } from 'motion/react';
import { useEffect, useState } from 'react';
import type { OrderSummary } from '../shared/data/data-source';
import {
  applyStep,
  initialPlacements,
  planPapers,
  type PaperStep,
  type Placements,
} from './paper-plan';

/**
 * orderSummaries が変わるたびに紙の配置を計画し、時間をおいた置き直し (飛ばした机の経由、
 * 失敗した紙を外す) をタイマーで行う。新しい更新が来たら、残りの置き直しは計画し直す。
 */
export function usePaperPlacements(summaries: readonly OrderSummary[]): Placements {
  const reducedMotion = useReducedMotion() ?? false;
  const [tracked, setTracked] = useState(summaries);
  const [placements, setPlacements] = useState(() => initialPlacements(summaries));
  const [steps, setSteps] = useState<readonly PaperStep[]>([]);

  // props の変化に合わせて state を直す (描画中に行う。Effect で入れ直さない)
  if (tracked !== summaries) {
    setTracked(summaries);
    // 購読の最初の値 (まだ何も無い) から初めてデータが届いたときは、画面を開いたときと同じく動かさずに置く
    const firstData = tracked.length === 0 && Object.keys(placements).length === 0;
    const plan = firstData
      ? { placements: initialPlacements(summaries), steps: [] }
      : planPapers(placements, summaries, { reducedMotion });
    setPlacements(plan.placements);
    setSteps(plan.steps);
  }

  useEffect(() => {
    const timers = steps.map((step) =>
      setTimeout(() => setPlacements((current) => applyStep(current, step)), step.at),
    );
    return () => timers.forEach(clearTimeout);
  }, [steps]);

  return placements;
}
