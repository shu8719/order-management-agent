import { orderSummary } from '../../test/order-summary';
import {
  applyStep,
  failedFlashMs,
  hopSeconds,
  initialPlacements,
  planPapers,
  staggerSeconds,
  visiblePapers,
  waypointSeconds,
} from './paper-plan';

const at = (
  id: string,
  stage: Parameters<typeof orderSummary>[0]['stage'],
  status = 'processing',
) => orderSummary({ id, receiptNo: Number(id.slice(1)), stage, status: status as never });

describe('initialPlacements', () => {
  it('最初に開いたときは、紙を今の机に置き、動かさない', () => {
    const placements = initialPlacements([at('o1', 'matching'), at('o2', 'done', 'confirmed')]);
    expect(Object.keys(placements)).toEqual(['o1']);
    expect(placements['o1']).toMatchObject({ desk: 'matching', moved: false, entered: false });
  });
});

describe('planPapers', () => {
  const motion = { reducedMotion: false };

  it('隣の机へ移る紙は、跳ねる動き (hopSeconds) で次の机へ置く', () => {
    const plan = planPapers(
      initialPlacements([at('o1', 'extraction')]),
      [at('o1', 'matching')],
      motion,
    );
    expect(plan.placements['o1']).toMatchObject({
      desk: 'matching',
      moved: true,
      duration: hopSeconds,
      delay: 0,
    });
    expect(plan.steps).toEqual([]);
  });

  it('同時に動く紙は staggerSeconds ずつずらす', () => {
    const before = initialPlacements([at('o1', 'intake'), at('o2', 'extraction')]);
    const plan = planPapers(before, [at('o1', 'extraction'), at('o2', 'matching')], motion);
    expect(plan.placements['o1']?.delay).toBe(0);
    expect(plan.placements['o2']?.delay).toBe(staggerSeconds);
  });

  it('段階を飛んだ紙は、飛ばした机を順に短く経由してから着く', () => {
    const plan = planPapers(
      initialPlacements([at('o1', 'extraction')]),
      [at('o1', 'reply')],
      motion,
    );
    expect(plan.placements['o1']).toMatchObject({ desk: 'matching', duration: waypointSeconds });
    expect(plan.steps).toEqual([
      { id: 'o1', at: waypointSeconds * 1000, desk: 'allocation', duration: waypointSeconds },
      { id: 'o1', at: waypointSeconds * 2000, desk: 'reply', duration: hopSeconds },
    ]);
  });

  it('awaiting_approval になった紙は課長の机 (確認待ちの箱) へ移る', () => {
    const plan = planPapers(
      initialPlacements([at('o1', 'reply')]),
      [at('o1', 'done', 'awaiting_approval')],
      motion,
    );
    expect(plan.placements['o1']?.desk).toBe('manager');
  });

  it('確定・差し戻しで紙を外す (消える動きは AnimatePresence)', () => {
    const before = initialPlacements([at('o1', 'done', 'awaiting_approval'), at('o2', 'matching')]);
    const plan = planPapers(
      before,
      [at('o1', 'done', 'confirmed'), at('o2', 'done', 'rejected')],
      motion,
    );
    expect(plan.placements).toEqual({});
  });

  it('失敗した紙は、赤い印を付けて机に残し、failedFlashMs 後に外す', () => {
    const plan = planPapers(
      initialPlacements([at('o1', 'allocation')]),
      [at('o1', 'allocation', 'failed')],
      motion,
    );
    expect(plan.placements['o1']).toMatchObject({ desk: 'allocation', failed: true });
    expect(plan.steps).toEqual([{ id: 'o1', at: failedFlashMs, desk: null, duration: 0 }]);
  });

  it('新しく届いた紙は entered にする', () => {
    const plan = planPapers({}, [at('o9', 'intake')], motion);
    expect(plan.placements['o9']).toMatchObject({ desk: 'intake', entered: true, moved: false });
  });

  it('動きを減らす設定では、経由もずらしもせず、次の机へ瞬時に移る', () => {
    const before = initialPlacements([at('o1', 'extraction'), at('o2', 'intake')]);
    const plan = planPapers(before, [at('o1', 'reply'), at('o2', 'extraction')], {
      reducedMotion: true,
    });
    expect(plan.placements['o1']).toMatchObject({ desk: 'reply', duration: 0, delay: 0 });
    expect(plan.placements['o2']).toMatchObject({ desk: 'extraction', duration: 0, delay: 0 });
    expect(plan.steps).toEqual([]);
  });

  it('経由の途中で更新が来たら、今いる机から続きを経由する', () => {
    const midway = planPapers(
      initialPlacements([at('o1', 'extraction')]),
      [at('o1', 'reply')],
      motion,
    );
    const again = planPapers(midway.placements, [at('o1', 'reply')], motion);
    expect(again.placements['o1']?.desk).toBe('allocation');
    expect(again.steps.map((s) => s.desk)).toEqual(['reply']);
  });
});

describe('applyStep', () => {
  it('次の机へ置き直し、desk が null なら外す', () => {
    const placements = initialPlacements([at('o1', 'matching')]);
    const moved = applyStep(placements, { id: 'o1', at: 300, desk: 'allocation', duration: 0.3 });
    expect(moved['o1']).toMatchObject({ desk: 'allocation', moved: true, duration: 0.3, delay: 0 });
    expect(applyStep(moved, { id: 'o1', at: 0, desk: null, duration: 0 })).toEqual({});
  });
});

describe('visiblePapers', () => {
  it('机の上の紙は 3 枚までにし、確認待ちを先に、同じなら古い順に並べる', () => {
    const summaries = [1, 2, 3, 4].map((n) =>
      orderSummary({
        id: `o${n}`,
        receiptNo: 1000 + n,
        stage: 'extraction',
        status: n === 4 ? 'needs_review' : 'processing',
        updatedAt: `2026-12-02T00:0${n}:00Z`,
      }),
    );
    const placements = initialPlacements(summaries);
    expect(visiblePapers(placements, 'extraction', summaries).map((p) => p.id)).toEqual([
      'o4',
      'o1',
      'o2',
    ]);
    expect(visiblePapers(placements, 'matching', summaries)).toEqual([]);
  });
});
