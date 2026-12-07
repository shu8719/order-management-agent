import { paperLimit } from '../shared/domain/paper';
import layout from '../../assets/office/layout.json';
import {
  alertSize,
  alertHop,
  crewLayout,
  paperArt,
  paperSpot,
  paperSpots,
  paperStackOffset,
  paperTag,
  roomSize,
} from './room-layout';

type Box = readonly [number, number, number, number];

function overlaps([ax, ay, aw, ah]: Box, [bx, by, bw, bh]: Box) {
  return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;
}

const box4 = (values: readonly number[]): Box => [values[0]!, values[1]!, values[2]!, values[3]!];

const ids = crewLayout.map((crew) => crew.id);
const people = ids.map((id) => ({ id, ...layout.people[id] }));
const bubbles = crewLayout.map((crew) => ({
  id: crew.id,
  box: [crew.bubble.left, crew.bubble.top, layout.bubble_size[0], layout.bubble_size[1]] as Box,
}));
const pcs = people.map(({ pc }) => box4(pc.box));
const frames = people.map(({ sprite_frame }) => box4(sprite_frame));
const visible = people.map(({ sprite_visible }) => box4(sprite_visible));
// 机の継ぎ目の矢印は絵に描いてある。札や「!」はそこにも掛けない
const arrows = layout.flow_arrows.map(({ box }) => box4(box));

/** 先頭の紙の札が、予算いっぱい (paperTag.maxWidth) に伸びたときの枠 */
function tagBox(desk: (typeof ids)[number]): Box {
  const spot = paperSpots[desk];
  const left =
    spot.tag.align === 'start' ? spot.left : spot.left + paperArt.width - paperTag.maxWidth;
  return [left, spot.top + spot.tag.top, paperTag.maxWidth, paperTag.height];
}

describe('部屋の座標は layout.json から作る', () => {
  it('部屋は 768×640', () => {
    expect(roomSize).toEqual({ width: 768, height: 640 });
  });

  it('吹き出しの位置・しっぽは layout.json のとおり。上の列 (受付・読取・照合) は人の上でしっぽが下、下の列 (在庫・回答・課長) は人の下でしっぽが上', () => {
    for (const crew of crewLayout) {
      const { box, tail } = layout.people[crew.id].bubble;
      expect([crew.bubble.left, crew.bubble.top]).toEqual([box[0], box[1]]);
      expect(crew.bubble.tail).toEqual({ direction: tail.direction, x: tail.x });
    }
    const up = crewLayout.filter((crew) => crew.bubble.tail.direction === 'up').map((c) => c.id);
    expect(up).toEqual(['allocation', 'reply', 'manager']);
    // 上の列は吹き出しが y 106、下の列は y 554 (layout.json のとおり)
    expect(crewLayout.map((crew) => crew.bubble.top)).toEqual([106, 106, 106, 554, 554, 554]);
    for (const crew of crewLayout) {
      const { seat } = crew;
      if (crew.bubble.tail.direction === 'up') expect(crew.bubble.top).toBeGreaterThan(seat.top);
      else expect(crew.bubble.top + layout.bubble_size[1]).toBeLessThanOrEqual(seat.top + 128);
    }
  });

  it('座った姿は 2 コマの横並びで、1 コマ 64×128', () => {
    for (const crew of crewLayout) {
      expect(crew.seat).toMatchObject({ width: 64, height: 128, frames: 2 });
    }
  });

  it('顔の窓 (42×36) は、どの顔の絵にも収まる', () => {
    for (const crew of crewLayout) {
      const { portrait } = crew;
      expect(portrait.faceLeft + 42).toBeLessThanOrEqual(portrait.width);
      expect(portrait.faceTop + 36).toBeLessThanOrEqual(portrait.height);
    }
  });
});

describe('番号 (1〜6) は紙の流れの順で、吹き出しの左上の badge にある', () => {
  it('step は 1〜6 の並び。badge は吹き出しの左上の内側 (吹き出しからの位置)', () => {
    expect(crewLayout.map((crew) => crew.step)).toEqual([1, 2, 3, 4, 5, 6]);
    for (const crew of crewLayout) {
      const { badge, box } = layout.people[crew.id].bubble;
      expect([crew.bubble.left + crew.badge.left, crew.bubble.top + crew.badge.top]).toEqual([
        badge[0],
        badge[1],
      ]);
      expect(crew.badge.size).toBe(badge[2]);
      expect(badge[2]).toBe(badge[3]);
      expect(box[0]).toBe(crew.bubble.left);
    }
  });
});

describe('「!」の位置', () => {
  it.each(ids)('%s: 弾んでも、吹き出し・パソコン・紙の場所に掛からず、部屋に収まる', (id) => {
    const alert = crewLayout.find((crew) => crew.id === id)!.alert;
    const box: Box = [alert.left, alert.top - alertHop, alertSize, alertSize + alertHop];
    expect(box[0]).toBeGreaterThanOrEqual(0);
    expect(box[1]).toBeGreaterThanOrEqual(0);
    expect(box[0] + box[2]).toBeLessThanOrEqual(roomSize.width);
    expect(box[1] + box[3]).toBeLessThanOrEqual(roomSize.height);
    for (const bubble of bubbles) expect(overlaps(box, bubble.box)).toBe(false);
    for (const other of [...pcs, ...frames, ...arrows]) expect(overlaps(box, other)).toBe(false);
    for (const desk of ids) {
      for (let index = 0; index < paperLimit; index += 1) {
        const spot = paperSpot(desk, index);
        expect(
          overlaps(box, [spot.left, spot.top, paperArt.width, paperArt.height]),
          `${id} の「!」と ${desk} の ${index + 1} 枚目の紙`,
        ).toBe(false);
      }
      expect(overlaps(box, tagBox(desk)), `${id} の「!」と ${desk} の札`).toBe(false);
    }
  });

  it.each(ids)('%s: 本人の顔の位置の近く (人の枠の横) にある', (id) => {
    const alert = crewLayout.find((crew) => crew.id === id)!.alert;
    const [x, y, w, h] = layout.people[id].sprite_visible;
    const gapX = Math.max(x - (alert.left + alertSize), alert.left - (x + w), 0);
    expect(gapX).toBeLessThanOrEqual(8);
    expect(alert.top).toBeGreaterThanOrEqual(y - 16);
    expect(alert.top).toBeLessThanOrEqual(y + h);
  });
});

describe('紙の置き場所と番号札の予算', () => {
  it('札の予算は 60px、紙は 24×32 (絵の大きさのまま)', () => {
    expect(paperTag.maxWidth).toBe(60);
    expect(paperArt).toMatchObject({ width: 24, height: 32 });
  });

  it.each(ids)('%s: 紙の山 (最大枚数) は人・パソコン・部屋の外に掛からない', (id) => {
    for (let index = 0; index < paperLimit; index += 1) {
      const spot = paperSpot(id, index);
      const box: Box = [spot.left, spot.top, paperArt.width, paperArt.height];
      expect(box[0]).toBeGreaterThanOrEqual(0);
      expect(box[1]).toBeGreaterThanOrEqual(0);
      expect(box[0] + box[2]).toBeLessThanOrEqual(roomSize.width);
      expect(box[1] + box[3]).toBeLessThanOrEqual(roomSize.height);
      for (const other of [...visible, ...pcs]) expect(overlaps(box, other)).toBe(false);
    }
  });

  it.each(ids)(
    '%s: 先頭の紙の札は予算の幅でも、人・パソコン・部屋の外・吹き出しに掛からない',
    (id) => {
      const tag = tagBox(id);
      expect(tag[0]).toBeGreaterThanOrEqual(0);
      expect(tag[1]).toBeGreaterThanOrEqual(0);
      expect(tag[0] + tag[2]).toBeLessThanOrEqual(roomSize.width);
      expect(tag[1] + tag[3]).toBeLessThanOrEqual(roomSize.height);
      for (const other of [...frames, ...pcs]) expect(overlaps(tag, other)).toBe(false);
      for (const bubble of bubbles) expect(overlaps(tag, bubble.box)).toBe(false);
      for (const arrow of arrows) expect(overlaps(tag, arrow)).toBe(false);
    },
  );

  it('札どうしも、他の机の先頭の紙にも掛からない', () => {
    for (const a of ids) {
      for (const b of ids) {
        if (a === b) continue;
        expect(overlaps(tagBox(a), tagBox(b)), `${a} と ${b} の札`).toBe(false);
        const spot = paperSpot(b, 0);
        expect(
          overlaps(tagBox(a), [spot.left, spot.top, paperArt.width, paperArt.height]),
          `${a} の札と ${b} の紙`,
        ).toBe(false);
      }
    }
  });

  it('紙の山は 1 枚ごとに右上へずれる', () => {
    for (const id of ids) {
      const first = paperSpot(id, 0);
      const second = paperSpot(id, 1);
      expect(second.left - first.left).toBe(paperStackOffset.left);
      expect(second.top - first.top).toBe(paperStackOffset.top);
    }
  });
});
