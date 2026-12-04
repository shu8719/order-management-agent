import type { AgentId } from '../shared/domain/agent-state';
import crewAllocation from '../../assets/office/crew-allocation.png';
import crewExtraction from '../../assets/office/crew-extraction.png';
import crewIntake from '../../assets/office/crew-intake.png';
import crewManager from '../../assets/office/crew-manager.png';
import crewMatching from '../../assets/office/crew-matching.png';
import crewReply from '../../assets/office/crew-reply.png';
import paperImage from '../../assets/office/paper.png';
import roomDay from '../../assets/office/room-day.png';
import roomNight from '../../assets/office/room-night.png';

// 部屋の座標。見本のモック (docs/superpowers/plans/pixel-office-mock/Main.dc.html) の値をそのまま持つ。
// 絵は 1 ドット = 3px の等倍で、拡大・縮小しない。単位は px、原点は部屋の左上。

export const roomSize = { width: 768, height: 600 } as const;

export const roomArt = { day: roomDay, night: roomNight } as const;

export const paperArt = { src: paperImage, width: 18, height: 24 } as const;

export type CrewId = AgentId | 'manager';

export interface CrewLayout {
  readonly id: CrewId;
  /** 吹き出し (幅 231)。左端と、部屋の下端からの高さ */
  readonly bubble: { readonly left: number; readonly bottom: number };
  /** キャラの絵の位置と大きさ */
  readonly sprite: {
    readonly src: string;
    readonly left: number;
    readonly top: number;
    readonly width: number;
    readonly height: number;
  };
  /** 確認待ちの「!」の位置 (キャラの右上) */
  readonly alert: { readonly left: number; readonly top: number };
}

export const bubbleWidth = 231;
export const alertSize = 22;

// 上段は左から 受付係・読取係・照合係、下段は 在庫係・回答係・課長 (モックのとおり)
export const crewLayout: readonly CrewLayout[] = [
  {
    id: 'intake',
    bubble: { left: 21, bottom: 306 },
    sprite: { src: crewIntake, left: 36, top: 312, width: 45, height: 69 },
    alert: { left: 80, top: 306 },
  },
  {
    id: 'extraction',
    bubble: { left: 270, bottom: 306 },
    sprite: { src: crewExtraction, left: 279, top: 309, width: 57, height: 72 },
    alert: { left: 323, top: 303 },
  },
  {
    id: 'matching',
    bubble: { left: 519, bottom: 306 },
    sprite: { src: crewMatching, left: 534, top: 312, width: 45, height: 69 },
    alert: { left: 578, top: 306 },
  },
  {
    id: 'allocation',
    bubble: { left: 21, bottom: 120 },
    sprite: { src: crewAllocation, left: 33, top: 498, width: 51, height: 69 },
    alert: { left: 77, top: 492 },
  },
  {
    id: 'reply',
    bubble: { left: 270, bottom: 120 },
    sprite: { src: crewReply, left: 282, top: 498, width: 51, height: 69 },
    alert: { left: 326, top: 492 },
  },
  {
    id: 'manager',
    bubble: { left: 519, bottom: 120 },
    sprite: { src: crewManager, left: 537, top: 504, width: 39, height: 63 },
    alert: { left: 581, top: 498 },
  },
];

/** 紙 (注文書) を置く場所。モックにある分だけ (Task 3 で、紙を机から机へ動かすときに足す) */
export const paperSpots = {
  /** 在庫係の机の前と、回答係の机の前 (モックでは 1.2 秒かけて前者から後者へ移る) */
  allocation: { left: 204, top: 510 },
  reply: { left: 453, top: 510 },
  /** 課長の机の「確認待ちの箱」に重ねる紙の山 (手前から奥へ) */
  managerStack: [
    { left: 690, top: 512 },
    { left: 694, top: 507 },
    { left: 698, top: 502 },
  ],
} as const;
