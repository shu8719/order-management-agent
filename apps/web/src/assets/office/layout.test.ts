import layout from './layout.json';

// tools/pixel-office/build.py が書き出す座標 (島型オフィス、4 倍、768×624) の形と決まりごと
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
  test('the room is 768×624 at 4×, with day and night back and front layers', () => {
    expect(layout.canvas).toMatchObject({ width: 768, height: 624, scale: 4 });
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

  test('six people sit in the paper flow order, each with a seat strip and a portrait', () => {
    expect(layout.flow).toEqual(crewIds);
    for (const p of people) {
      expect(files).toHaveProperty(`./${p.seat.src}`);
      expect(files).toHaveProperty(`./${p.portrait.src}`);
      expect([p.seat.left, p.seat.top, p.seat.width, p.seat.height]).toEqual(p.sprite_frame);
      expect(p.seat.frames).toBeGreaterThanOrEqual(1);
      expect(p.portrait.faceLeft + 42).toBeLessThanOrEqual(p.portrait.width);
      expect(p.portrait.faceTop + 36).toBeLessThanOrEqual(p.portrait.height);
    }
  });

  test('every PC is centred on its person (the end seat: in the same row)', () => {
    for (const p of people) {
      const [x, y, w, h] = p.sprite_frame as [number, number, number, number];
      if (p.id === 'reply') {
        const [, py, , ph] = p.pc.box as [number, number, number, number];
        expect(py < y + h && y < py + ph).toBe(true);
      } else {
        expect(p.pc.center_x).toBe(x + w / 2);
      }
    }
  });

  test('bubbles are 231×80; below the two people facing away, tails up; above the others, tails down', () => {
    expect(layout.bubble_size).toEqual([231, 80]);
    for (const p of people) {
      const [, , w, h] = p.bubble.box as [number, number, number, number];
      expect([w, h]).toEqual([231, 80]);
      const below = p.id === 'matching' || p.id === 'allocation';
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
