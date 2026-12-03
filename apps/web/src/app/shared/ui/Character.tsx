import './Character.css';

export type CharacterKind = 'worker' | 'manager';

/** 表情。作業中・待機=normal、確認待ち=worried (困り眉)、完了=happy (にっこり)。 */
export type CharacterMood = 'normal' | 'worried' | 'happy';

/** 繰り返しの小さな動き。CSS アニメーションで、動きを減らす設定では止まる。 */
export type CharacterMotion = 'typing' | 'breathing' | 'none';

/** 見せる範囲。全身 (机の上)・上半身 (確認画面のせりふ)・顔 (段階の進み具合のアイコン) */
export type CharacterCrop = 'full' | 'bust' | 'face';

const viewBoxes: Record<CharacterCrop, string> = {
  full: '0 0 70 74',
  bust: '4 4 62 70',
  face: '12 5 46 46',
};

interface CharacterProps {
  kind: CharacterKind;
  mood: CharacterMood;
  motion?: CharacterMotion;
  crop?: CharacterCrop;
}

function Eyes({ mood }: { mood: CharacterMood }) {
  if (mood === 'happy') {
    return (
      <>
        <path className="character-line" d="M25 32 Q28 28 31 32" />
        <path className="character-line" d="M39 32 Q42 28 45 32" />
      </>
    );
  }
  return (
    <>
      <ellipse className="character-ink" cx="28" cy="31" rx="2.1" ry="2.8" />
      <ellipse className="character-ink" cx="42" cy="31" rx="2.1" ry="2.8" />
    </>
  );
}

// 困り眉: 眉の内側 (鼻に近い方) を上げる
function WorriedBrows({ y }: { y: number }) {
  return (
    <>
      <path className="character-line" d={`M23 ${y + 3} L31 ${y}`} />
      <path className="character-line" d={`M47 ${y + 3} L39 ${y}`} />
    </>
  );
}

const mouths: Record<CharacterMood, string> = {
  normal: 'M31 38 Q35 41 39 38',
  worried: 'M30 40 Q32.5 38 35 40 Q37.5 42 40 40',
  happy: 'M29 37 Q35 44 41 37',
};

function WorkerFace({ mood }: { mood: CharacterMood }) {
  return (
    <>
      <path
        className="character-hair character-hair-outlined"
        d="M15 27 Q14 7 35 7 Q56 7 55 27 Q50 16 38 17 Q33 22 22 21 Q17 23 15 27 Z"
      />
      <Eyes mood={mood} />
      {mood === 'worried' && <WorriedBrows y={22} />}
    </>
  );
}

function ManagerEyes({ mood }: { mood: CharacterMood }) {
  if (mood === 'happy') return <Eyes mood="happy" />;
  return (
    <>
      <rect className="character-glasses" x="22" y="26" width="10" height="8" rx="3" />
      <rect className="character-glasses" x="38" y="26" width="10" height="8" rx="3" />
      <ellipse className="character-ink" cx="27" cy="30" rx="1.6" ry="2" />
      <ellipse className="character-ink" cx="43" cy="30" rx="1.6" ry="2" />
    </>
  );
}

function ManagerFace({ mood }: { mood: CharacterMood }) {
  return (
    <>
      <path
        className="character-hair"
        d="M15 25 Q16 7 35 7 Q54 7 55 25 Q52 13 35 14 Q19 13 15 25 Z"
      />
      <ManagerEyes mood={mood} />
      <path className="character-line" d="M32 30 H38" />
      {mood === 'worried' && <WorriedBrows y={21} />}
    </>
  );
}

/**
 * 2 頭身のキャラクター (見た目の設計書 5.3、モック mock-2-palette.html の worker と boss)。
 * 全員が紺のスーツで、ネクタイと社員証の帯は係の色 (親が --agent-color に渡す)。課長は眼鏡で、社員証は無い。
 * 色はすべて CSS の Semantic token で塗り、SVG の中に生の色を書かない。
 */
export function Character({ kind, mood, motion = 'none', crop = 'full' }: CharacterProps) {
  const isManager = kind === 'manager';
  return (
    <svg
      className="character"
      data-motion={motion}
      viewBox={viewBoxes[crop]}
      aria-hidden="true"
      focusable="false"
    >
      <g className="character-body">
        <path className="character-suit" d="M12 74 Q12 48 35 48 Q58 48 58 74 Z" />
        <path className="character-shirt" d="M26 49 L35 66 L44 49 Q35 47 26 49 Z" />
        <path className="character-tie" d="M33 51 L35 64 L37 51 Z" />
        {!isManager && (
          <>
            <rect className="character-badge" x="44" y="58" width="8" height="10" rx="1.5" />
            <rect className="character-badge-band" x="44" y="58" width="8" height="3" />
          </>
        )}
        <circle className="character-face" cx="35" cy="28" r="20" />
        {isManager ? <ManagerFace mood={mood} /> : <WorkerFace mood={mood} />}
        <circle className="character-cheek" cx="23" cy="37" r="2.8" />
        <circle className="character-cheek" cx="47" cy="37" r="2.8" />
        <path className="character-line" d={mouths[mood]} />
      </g>
    </svg>
  );
}
