import { paperLimit } from '../shared/domain/paper';
import {
  crewLayout,
  paperArt,
  paperSpot,
  paperSpots,
  paperStackOffset,
  paperTag,
  roomSize,
} from './room-layout';

describe('紙の置き場所', () => {
  const desks = crewLayout.map((layout) => layout.id);

  it.each(desks)('%s: 紙の山と札が、キャラにも部屋の外にも掛からない', (desk) => {
    const spot = paperSpots[desk];
    const last = paperSpot(desk, paperLimit - 1);
    if (spot.tagSide === 'right') {
      const right = last.left + paperArt.width + paperTag.gap + paperTag.maxWidth;
      expect(right).toBeLessThanOrEqual(spot.limit);
      expect(spot.limit).toBeLessThanOrEqual(roomSize.width);
    } else {
      // 札は紙の左に付く (山の先頭の紙)。キャラと「!」の右端 (limit) より右に収まる
      expect(spot.left - paperTag.gap - paperTag.maxWidth).toBeGreaterThanOrEqual(spot.limit);
      expect(last.left + paperArt.width).toBeLessThanOrEqual(roomSize.width);
    }
  });

  it('山は 1 枚ごとに右上へずれ、部屋の中に収まる', () => {
    for (const desk of desks) {
      const first = paperSpot(desk, 0);
      const second = paperSpot(desk, 1);
      expect(second.left - first.left).toBe(paperStackOffset.left);
      expect(second.top - first.top).toBe(paperStackOffset.top);
      expect(paperSpot(desk, paperLimit - 1).top).toBeGreaterThanOrEqual(0);
    }
  });
});
