import { m } from 'motion/react';
import type { PaperPlacement } from './paper-plan';

interface PaperProps {
  placement: PaperPlacement;
}

const ease = [0.5, 0, 0.3, 1] as const;

// 別の机から移ってきた紙は、ぴょんと跳ねる (Motion の layout アニメーションの位置の移動に重ねる)
function hop(moved: boolean) {
  return moved
    ? { initial: { y: 0, rotate: 0 }, animate: { y: [0, -26, 0], rotate: [0, -8, 0] } }
    : { initial: false as const, animate: { y: 0, rotate: 0 } };
}

// 新しく届いた紙は、上から置かれる
function appear(entered: boolean) {
  return entered ? { opacity: 0, y: -12 } : false;
}

/**
 * 机の上の紙 (注文書)。注文 ID で一意の layoutId を持ち、別の机に置き直されると、
 * 前の机の位置から跳ねて移る (Motion の layout アニメーション)。
 * Motion には位置・透明度・回転だけを任せ、色と影は CSS (Semantic token) で書く。
 * 外すときの動きは、親の AnimatePresence の custom (今も机の上にある紙の ID) で決める:
 * 別の机へ移っただけの紙はすぐ消し、確定・差し戻し・失敗で外れた紙は上へ抜けていく。
 */
export function Paper({ placement }: PaperProps) {
  const { id, receiptNo, failed, moved, entered, duration, delay } = placement;
  return (
    <m.span
      className="paper"
      data-failed={failed}
      layoutId={`paper-${id}`}
      layout="position"
      // 前の机の紙と cross-fade させない (移る間も紙を見せたまま跳ねさせる)
      layoutCrossfade={false}
      initial={appear(entered)}
      animate={{ opacity: 1, y: 0 }}
      exit="leave"
      variants={{
        leave: (present: ReadonlySet<string>) =>
          present.has(id)
            ? { opacity: 0, transition: { duration: 0 } }
            : { opacity: 0, y: -18, transition: { duration: 0.4, ease } },
      }}
      transition={{ layout: { duration, delay, ease }, default: { duration: 0.35, ease } }}
    >
      <m.span
        className="paper-sheet"
        {...hop(moved)}
        transition={{ duration, delay, times: [0, 0.45, 1], ease: 'easeInOut' }}
      >
        <svg className="paper-icon" viewBox="0 0 34 42" aria-hidden="true" focusable="false">
          <path className="paper-body" d="M2 2 H24 L32 10 V40 H2 Z" />
          <path className="paper-fold" d="M24 2 V10 H32" />
          <path className="paper-lines" d="M8 18 H26 M8 24 H26 M8 30 H20" />
        </svg>
        <span className="paper-number">#{receiptNo}</span>
        {failed && <span className="paper-failed">×</span>}
      </m.span>
    </m.span>
  );
}
