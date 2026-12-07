import layout from '../../assets/office/layout.json';
import {
  artUrl,
  crewPortraits,
  type CrewId,
  type CrewPortrait,
} from '../../assets/office/crew-sprites';

// 部屋の座標。島型オフィスの絵と一緒に tools/pixel-office/build.py が書き出す layout.json から作る。
// 絵は 1 ドット = 4px の等倍で、拡大・縮小しない。単位は px、原点は部屋の左上。

export const roomSize = { width: layout.canvas.width, height: layout.canvas.height } as const;

/** 部屋の絵は奥と手前の 2 枚 (昼夜とも)。人はこの間に挟まる */
export const roomArt = {
  back: { day: artUrl(layout.layers.back.day), night: artUrl(layout.layers.back.night) },
  front: { day: artUrl(layout.layers.front.day), night: artUrl(layout.layers.front.night) },
} as const;

export const paperArt = {
  src: artUrl(layout.paper.src),
  width: layout.paper.width,
  height: layout.paper.height,
} as const;

export type { CrewId };

export interface CrewSeat {
  readonly src: string;
  readonly left: number;
  readonly top: number;
  /** 1 コマの大きさ (横並びの絵の 1 コマぶん) */
  readonly width: number;
  readonly height: number;
  /** コマ数。2 コマ以上ならタイピングで、その場でコマを切り替える */
  readonly frames: number;
}

export interface CrewLayout {
  readonly id: CrewId;
  /** 吹き出し (幅 231、高さ 80)。左上と、しっぽ。x は吹き出しの左端からの、しっぽの先の位置 */
  readonly bubble: {
    readonly left: number;
    readonly top: number;
    readonly tail: { readonly direction: 'down' | 'up'; readonly x: number };
  };
  /** 紙の流れの順の番号 (1〜6)。吹き出しの左上に出す */
  readonly step: number;
  /** 番号の札の、吹き出しの左上からの位置と、1 辺の大きさ */
  readonly badge: { readonly left: number; readonly top: number; readonly size: number };
  /** 部屋の中の座った姿 (タイピングの 2 コマ) */
  readonly seat: CrewSeat;
  /** カードと確認画面の、正面向きの顔 */
  readonly portrait: CrewPortrait;
  /** 確認待ちの「!」の位置 (人の頭のそば) */
  readonly alert: { readonly left: number; readonly top: number };
}

export const bubbleSize = { width: layout.bubble_size[0], height: layout.bubble_size[1] } as const;
export const alertSize = 22;
/** 「!」の弾み (OfficeRoom.css の room-hop の translate の大きさ)。吹き出しに掛からないよう、置き場所の余白に数える */
export const alertHop = 6;

// 「!」は人の頭のそば (人の枠 sprite_visible のすぐ横、頭の高さ)。上の列は人の左、下の列は人の右。
// 吹き出し (しっぽとバッジを含む)・パソコン・紙の場所・札・机の継ぎ目の矢印に、弾んでも掛からない場所。room-layout.test.ts が確かめる
const alertSpots: Readonly<Record<CrewId, { left: number; top: number }>> = {
  intake: { left: 134, top: 208 },
  extraction: { left: 326, top: 208 },
  matching: { left: 522, top: 212 },
  allocation: { left: 610, top: 442 },
  reply: { left: 418, top: 442 },
  manager: { left: 222, top: 442 },
};

// 並びは受付係・読取係・照合係・在庫係・回答係・課長 (紙の流れの順)
export const crewLayout: readonly CrewLayout[] = layout.flow.map((flowId) => {
  const id = flowId as CrewId;
  const person = layout.people[id];
  const [left, top] = person.bubble.box;
  const { badge } = person.bubble;
  return {
    id,
    step: person.step,
    badge: { left: badge[0] - left!, top: badge[1] - top!, size: badge[2] },
    bubble: {
      left: left!,
      top: top!,
      tail: {
        direction: person.bubble.tail.direction === 'up' ? 'up' : 'down',
        x: person.bubble.tail.x,
      },
    },
    seat: {
      src: artUrl(person.seat.src),
      left: person.seat.left,
      top: person.seat.top,
      width: person.seat.width,
      height: person.seat.height,
      frames: person.seat.frames,
    },
    portrait: crewPortraits[id],
    alert: alertSpots[id],
  };
});

export interface PaperDesk {
  readonly left: number;
  readonly top: number;
  /**
   * 受付番号の札を、先頭の紙のどこに置くか。align は紙の左端 (start) か右端 (end) にそろえる (end は左へ伸びる)。
   * top は紙の上端から札の上端までの距離 (紙より下なら 32 より大きい、上なら負)
   */
  readonly tag: { readonly align: 'start' | 'end'; readonly top: number };
}

/** 受付番号の札 (4 桁の #1041) の幅の上限・高さ・紙との間 (px)。部屋の絵の中の固定の大きさ。
 * CSS は OfficeRoom.css の .room-paper-tag (--s-size-scene-tag-max = 60px、6 文字以上は小さい字、行の高さ 18px) で揃える */
export const paperTag = { maxWidth: 60, height: 18, gap: 2 } as const;

const below = paperArt.height + paperTag.gap;
const above = -(paperTag.gap + paperTag.height);

// 札の置き場 (位置は layout.json の paper_spot が正本。ここは札をどちらへ伸ばすかだけ)。
// 上の列 (受付・読取・照合) は、紙の下だと机の継ぎ目の矢印に掛かるので、紙の上 (机の奥の縁) に置く。
// 下の列 (在庫・回答・課長) は紙の下で、パソコンのある右ではなく左へ伸ばす (紙の右端にそろえる)。
// 紙の山 (3 枚) と予算いっぱいの札が人・パソコン・吹き出し・矢印・隣の札に掛からないことは room-layout.test.ts が確かめる
const tagPlacement: Readonly<Record<CrewId, PaperDesk['tag']>> = {
  intake: { align: 'start', top: above },
  extraction: { align: 'start', top: above },
  matching: { align: 'start', top: above },
  allocation: { align: 'end', top: below },
  reply: { align: 'end', top: below },
  manager: { align: 'end', top: below },
};

/** 紙 (注文書) を机の上に置く基準の位置。layout.json の paper_spot (パソコンの横) のとおり */
export const paperSpots: Readonly<Record<CrewId, PaperDesk>> = Object.fromEntries(
  layout.flow.map((flowId) => {
    const id = flowId as CrewId;
    const [left, top] = layout.people[id].paper_spot;
    return [id, { left: left!, top: top!, tag: tagPlacement[id] }];
  }),
) as Record<CrewId, PaperDesk>;

/** 同じ机に何枚もあるときは、1 枚ごとに右上へ少しずらして重ねる。数字の札は先頭 (いちばん手前) の紙だけ */
export const paperStackOffset = { left: 4, top: -5 } as const;

export function paperSpot(desk: CrewId, index: number) {
  const base = paperSpots[desk];
  return {
    left: base.left + paperStackOffset.left * index,
    top: base.top + paperStackOffset.top * index,
    tag: base.tag,
  };
}
