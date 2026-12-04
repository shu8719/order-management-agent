import { m } from 'motion/react';
import type { CSSProperties } from 'react';
import { paperArt } from './room-layout';
import type { PaperPlacement } from './paper-plan';

interface RoomPaperProps {
  placement: PaperPlacement;
  /** 部屋の上の位置 (px)。左上が原点 */
  spot: {
    readonly left: number;
    readonly top: number;
    readonly tag: { readonly align: 'start' | 'end'; readonly top: number };
  };
  /** 数字の札を付ける (山の先頭の紙だけ) */
  tagged: boolean;
  /** 重なりの順 (大きいほど手前) */
  depth: number;
  /** 「動きを止める」か動きを減らす設定。途中を見せずに置く */
  still: boolean;
}

// モックの `steps(8, end)`: 8 コマで進み、最後に着く
const stepFrames = 8;
const steps8 = (progress: number) => Math.floor(progress * stepFrames) / stepFrames;
// Motion は関数のイージングをブラウザのアニメーション (WAAPI) の linear() に変換し、段の継ぎ目が
// 1〜2 フレームのなだらかな傾きになる。onUpdate があると Motion が自分でフレームごとに値を置くので、
// 段が切れ目なく 8 コマに見える (motion 14.14 の内部の判定 hasOnUpdate / supportsBrowserAnimation による。Motion を上げたら、
// 8 コマの全フレーム記録をやり直して確かめる)。
const mainThread = () => undefined;

/** 札の文字数がこれ以上 (5 桁の受付番号) なら、小さい字にして paperTag.maxWidth に収める */
const compactTagLength = 6;

/**
 * 部屋の上の紙 (注文書) と受付番号の札 (#1041)。机の位置へ Motion の animate で移る
 * (部屋は 1 つの座標なので layoutId は使わない)。動きは 8 コマの段階つき。
 * 色・余白・枠は CSS、Motion には位置と透明度だけを任せる。
 * data-* は、紙が今どの机にいて、どれだけかけて移ったかを確かめるためのもの。
 */
export function RoomPaper({ placement, spot, still, tagged, depth }: RoomPaperProps) {
  const { receiptNo, desk, failed, entered } = placement;
  const tagText = `#${receiptNo}`;
  const { duration, delay } = still ? { duration: 0, delay: 0 } : placement;
  const target = { x: spot.left, y: spot.top, opacity: 1 };
  return (
    <m.div
      className="room-paper room-art"
      data-paper={receiptNo}
      data-desk={desk}
      data-travel={duration}
      data-failed={failed}
      data-tag-align={spot.tag.align}
      style={{ zIndex: depth, '--tag-top': `${spot.tag.top}px` } as CSSProperties}
      initial={entered && !still ? { ...target, opacity: 0 } : false}
      animate={target}
      exit={{ opacity: 0, transition: { duration: 0 } }}
      transition={{ duration, delay, ease: steps8, onUpdate: mainThread }}
    >
      <img
        className="room-paper-image"
        src={paperArt.src}
        alt=""
        width={paperArt.width}
        height={paperArt.height}
      />
      {tagged && (
        <span className="room-paper-tag" data-compact={tagText.length >= compactTagLength}>
          {tagText}
        </span>
      )}
    </m.div>
  );
}
