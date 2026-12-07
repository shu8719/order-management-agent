import layout from './layout.json';

// tools/pixel-office/build.py が書き出す座標 (3×2 の島型オフィス、4 倍、768×640) の形と決まりごと
type Box = readonly number[];

const files = import.meta.glob('./*.png');
const crewIds = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'] as const;

function overlaps(a: Box, b: Box) {
  const [ax, ay, aw, ah] = a as [number, number, number, number];
  const [bx, by, bw, bh] = b as [number, number, number, number];
  return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;
}

function contains(outer: Box, inner: Box) {
  const [ox, oy, ow, oh] = outer as [number, number, number, number];
  const [ix, iy, iw, ih] = inner as [number, number, number, number];
  return ix >= ox && iy >= oy && ix + iw <= ox + ow && iy + ih <= oy + oh;
}

const room: Box = [0, 0, layout.canvas.width, layout.canvas.height];
const people = crewIds.map((id) => ({ id, ...layout.people[id] }));

describe('office layout.json', () => {
  test('the room is 768×640 at 4×, with day and night back and front layers', () => {
    expect(layout.canvas).toMatchObject({ width: 768, height: 640, scale: 4 });
    for (const name of [
      layout.layers.back.day,
      layout.layers.back.night,
      layout.layers.front.day,
      layout.layers.front.night,
      layout.paper.src,
    ]) {
      expect(files).toHaveProperty(`./${name}`);
    }
  });

  test('six people sit in the paper flow order, numbered 1 to 6, each with a seat strip and a portrait', () => {
    expect(layout.flow).toEqual(crewIds);
    for (const [i, p] of people.entries()) {
      expect(p.step).toBe(i + 1);
      expect(files).toHaveProperty(`./${p.seat.src}`);
      expect(files).toHaveProperty(`./${p.portrait.src}`);
      expect([p.seat.left, p.seat.top, p.seat.width, p.seat.height]).toEqual(p.sprite_frame);
      expect(p.seat.frames).toBeGreaterThanOrEqual(1);
      expect(p.portrait.faceLeft + 42).toBeLessThanOrEqual(p.portrait.width);
      expect(p.portrait.faceTop + 36).toBeLessThanOrEqual(p.portrait.height);
    }
  });

  test('the top row (1 to 3) faces down and the bottom row (4 to 6) faces up, opposite each other', () => {
    const column = (id: (typeof crewIds)[number]) => layout.people[id].sprite_frame[0];
    expect(people.map((p) => p.facing)).toEqual(['down', 'down', 'down', 'up', 'up', 'up']);
    expect(column('allocation')).toBe(column('matching'));
    expect(column('reply')).toBe(column('extraction'));
    expect(column('manager')).toBe(column('intake'));
  });

  test('every PC is centred on its person', () => {
    for (const p of people) {
      const [x, , w] = p.sprite_frame as [number, number, number];
      expect(p.pc.center_x).toBe(x + w / 2);
    }
  });

  test('bubbles are 231×80 with the step badge inside; below the people facing away (tails up), above the others (tails down)', () => {
    expect(layout.bubble_size).toEqual([231, 80]);
    for (const p of people) {
      const [, , w, h] = p.bubble.box as [number, number, number, number];
      expect([w, h]).toEqual([231, 80]);
      expect(contains(p.bubble.box, p.bubble.badge)).toBe(true);
      const below = p.facing === 'up';
      expect(p.bubble.tail.direction).toBe(below ? 'up' : 'down');
      const [, by] = p.bubble.box as [number, number];
      const [, vy] = p.sprite_visible as [number, number];
      expect(below ? by > vy : by < vy).toBe(true);
    }
  });

  test('bubbles stay in the room and cover no face, PC, paper spot, other bubble or the pause button', () => {
    for (const p of people) {
      expect(contains(room, p.bubble.box)).toBe(true);
      expect(overlaps(p.bubble.box, layout.pause_button.box)).toBe(false);
      for (const q of people) {
        if (q.id !== p.id) expect(overlaps(p.bubble.box, q.bubble.box)).toBe(false);
        expect(overlaps(p.bubble.box, q.sprite_visible)).toBe(false);
        expect(overlaps(p.bubble.box, q.pc.box)).toBe(false);
        expect(overlaps(p.bubble.box, q.paper_spot)).toBe(false);
      }
    }
  });

  test('the flow arrows sit on the island, clear of every PC and paper spot', () => {
    expect(layout.flow_arrows.map((a) => a.direction)).toEqual([
      'right',
      'left',
      'right',
      'left',
      'down',
    ]);
    for (const a of layout.flow_arrows) {
      for (const p of people) {
        expect(overlaps(a.box, p.pc.box)).toBe(false);
        expect(overlaps(a.box, p.paper_spot)).toBe(false);
      }
    }
  });

  test('paper spots sit beside the PC, not under a person', () => {
    for (const p of people) {
      expect(contains(room, p.paper_spot)).toBe(true);
      for (const q of people) {
        expect(overlaps(p.paper_spot, q.sprite_visible)).toBe(false);
        expect(overlaps(p.paper_spot, q.pc.box)).toBe(false);
      }
    }
  });
});
