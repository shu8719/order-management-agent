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
}

/** 係のドット絵 (等倍、1 ドット = 3px)。部屋と確認画面 (せりふ・段階の進み具合) で同じ絵を使う */
export const crewSprites: Readonly<Record<CrewId, CrewSprite>> = {
  intake: { src: crewIntake, width: 45, height: 69 },
  extraction: { src: crewExtraction, width: 57, height: 72 },
  matching: { src: crewMatching, width: 45, height: 69 },
  allocation: { src: crewAllocation, width: 51, height: 69 },
  reply: { src: crewReply, width: 51, height: 69 },
  manager: { src: crewManager, width: 39, height: 63 },
};
