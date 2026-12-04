import crewAllocation from './crew-allocation.png';
import crewExtraction from './crew-extraction.png';
import crewIntake from './crew-intake.png';
import crewManager from './crew-manager.png';
import crewMatching from './crew-matching.png';
import crewReply from './crew-reply.png';

export type CrewId = 'intake' | 'extraction' | 'matching' | 'allocation' | 'reply' | 'manager';

export interface CrewSprite {
  readonly src: string;
  readonly width: number;
  readonly height: number;
  /** 顔の窓 (StageProgress) に目と口を入れるための、絵を上へずらす量 (px、3 の倍数でドットに合わせる) */
  readonly faceTop: number;
}

/** 係のドット絵 (等倍、1 ドット = 3px)。部屋と確認画面 (せりふ・段階の進み具合) で同じ絵を使う */
export const crewSprites: Readonly<Record<CrewId, CrewSprite>> = {
  intake: { src: crewIntake, width: 45, height: 69, faceTop: 12 },
  extraction: { src: crewExtraction, width: 57, height: 72, faceTop: 15 },
  matching: { src: crewMatching, width: 45, height: 69, faceTop: 12 },
  allocation: { src: crewAllocation, width: 51, height: 69, faceTop: 12 },
  reply: { src: crewReply, width: 51, height: 69, faceTop: 12 },
  manager: { src: crewManager, width: 39, height: 63, faceTop: 6 },
};
