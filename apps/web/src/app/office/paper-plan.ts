import type { OrderSummary } from '../shared/data/data-source';
import { compareByPriority } from '../shared/domain/agent-state';
import { deskRoute, paperDesk, paperLimit, type DeskId } from '../shared/domain/paper';

// 紙 (注文書) を、どの机にいつ置くかの計画。見た目だけのもので、係の状態・吹き出し・数字は
// 常に orderSummaries の本当の値から出す (表示を遅らせる層は作らない)。

/** 隣の机へ跳ねて移る長さ (秒)。見た目の設計書 5.3 の 0.6〜0.9 秒 */
export const hopSeconds = 0.75;
/** 段階を飛んだときに、飛ばした机を経由する 1 机あたりの長さ (秒) */
export const waypointSeconds = 0.3;
/** 同時に動く紙をずらす間隔 (秒)。0.1〜0.2 秒 */
export const staggerSeconds = 0.15;
/** 失敗した紙に赤い印を出しておく長さ (ミリ秒) */
export const failedFlashMs = 1200;

export interface PaperPlacement {
  readonly id: string;
  readonly receiptNo: number;
  readonly desk: DeskId;
  /** 失敗して、消える前に赤い印を出している */
  readonly failed: boolean;
  /** この机へ移ってきた (跳ねる動きを出す) */
  readonly moved: boolean;
  /** 新しく現れた */
  readonly entered: boolean;
  /** 移る動きの長さと遅れ (秒) */
  readonly duration: number;
  readonly delay: number;
}

export type Placements = Readonly<Record<string, PaperPlacement>>;

/** 時間をおいて行う置き直し。desk が null なら紙を外す。 */
export interface PaperStep {
  readonly id: string;
  /** 計画を立ててからのミリ秒 */
  readonly at: number;
  readonly desk: DeskId | null;
  readonly duration: number;
}

export interface PaperPlan {
  readonly placements: Placements;
  readonly steps: readonly PaperStep[];
}

function byReceiptNo(summaries: readonly OrderSummary[]) {
  return [...summaries].sort((a, b) => a.receiptNo - b.receiptNo);
}

function still(summary: OrderSummary, desk: DeskId): PaperPlacement {
  return {
    id: summary.id,
    receiptNo: summary.receiptNo,
    desk,
    failed: false,
    moved: false,
    entered: false,
    duration: 0,
    delay: 0,
  };
}

/** 画面を開いたときの配置。紙は今の机にあり、動かさない。 */
export function initialPlacements(summaries: readonly OrderSummary[]): Placements {
  const placements: Record<string, PaperPlacement> = {};
  for (const summary of summaries) {
    const desk = paperDesk(summary);
    if (desk) placements[summary.id] = still(summary, desk);
  }
  return placements;
}

interface MotionOptions {
  readonly reducedMotion: boolean;
}

// 紙を before.desk から target へ移す。飛ばした机があれば、1 つ目に置いて残りを steps にする
function move(
  before: PaperPlacement,
  target: DeskId,
  delay: number,
  { reducedMotion }: MotionOptions,
): PaperPlan & { placement: PaperPlacement } {
  const route = reducedMotion ? [] : deskRoute(before.desk, target);
  const base = { ...before, failed: false, moved: true, entered: false, delay };
  const first = route[0];
  if (first === undefined) {
    return {
      placement: { ...base, desk: target, duration: reducedMotion ? 0 : hopSeconds },
      placements: {},
      steps: [],
    };
  }
  const stops = [...route.slice(1), target];
  return {
    placement: { ...base, desk: first, duration: waypointSeconds },
    placements: {},
    steps: stops.map((desk, index) => ({
      id: before.id,
      at: Math.round((delay + waypointSeconds * (index + 1)) * 1000),
      desk,
      duration: index === stops.length - 1 ? hopSeconds : waypointSeconds,
    })),
  };
}

// 机の上に置かない注文の紙。失敗した紙は赤い印を出してから外し、確定・差し戻しはすぐ外す
// (消える動きは AnimatePresence)
function leave(summary: OrderSummary, previous: PaperPlacement | undefined): PaperPlan | null {
  if (summary.status !== 'failed' || !previous || previous.failed) return null;
  return {
    placements: { [summary.id]: { ...previous, failed: true, moved: false, entered: false } },
    steps: [{ id: summary.id, at: failedFlashMs, desk: null, duration: 0 }],
  };
}

// 動かない紙 (新しく届いた紙、同じ机に残る紙)。動く紙なら null
function stay(
  summary: OrderSummary,
  previous: PaperPlacement | undefined,
  target: DeskId,
): PaperPlacement | null {
  if (!previous) return { ...still(summary, target), entered: true };
  return previous.desk === target ? { ...previous, moved: false, entered: false } : null;
}

/** 新しい orderSummaries に合わせて、紙の配置と、時間をおいて行う置き直しを決める。 */
export function planPapers(
  before: Placements,
  summaries: readonly OrderSummary[],
  options: MotionOptions,
): PaperPlan {
  const placements: Record<string, PaperPlacement> = {};
  const steps: PaperStep[] = [];
  let moving = 0;
  for (const summary of byReceiptNo(summaries)) {
    const previous = before[summary.id];
    const target = paperDesk(summary);
    const planned =
      target === null
        ? leave(summary, previous)
        : planOne(
            summary,
            previous,
            target,
            () => {
              const delay = options.reducedMotion ? 0 : moving * staggerSeconds;
              moving += 1;
              return delay;
            },
            options,
          );
    if (!planned) continue;
    Object.assign(placements, planned.placements);
    steps.push(...planned.steps);
  }
  return { placements, steps };
}

function planOne(
  summary: OrderSummary,
  previous: PaperPlacement | undefined,
  target: DeskId,
  nextDelay: () => number,
  options: MotionOptions,
): PaperPlan {
  const stayed = stay(summary, previous, target);
  if (stayed || !previous) {
    return { placements: stayed ? { [summary.id]: stayed } : {}, steps: [] };
  }
  const moved = move(previous, target, nextDelay(), options);
  return { placements: { [summary.id]: moved.placement }, steps: moved.steps };
}

/** 時間をおいた置き直しを 1 つ行う。 */
export function applyStep(placements: Placements, step: PaperStep): Placements {
  const current = placements[step.id];
  if (!current) return placements;
  const next = { ...placements };
  if (step.desk === null) delete next[step.id];
  else
    next[step.id] = { ...current, desk: step.desk, moved: true, duration: step.duration, delay: 0 };
  return next;
}

/** その机の上に見せる紙。確認待ちを先にし、同じなら古い順に、上限の枚数まで。 */
export function visiblePapers(
  placements: Placements,
  desk: DeskId,
  summaries: readonly OrderSummary[],
): PaperPlacement[] {
  const summaryById = new Map(summaries.map((s) => [s.id, s]));
  return Object.values(placements)
    .filter((p) => p.desk === desk)
    .sort((a, b) => {
      const sa = summaryById.get(a.id);
      const sb = summaryById.get(b.id);
      return sa && sb ? compareByPriority(sa, sb) : a.receiptNo - b.receiptNo;
    })
    .slice(0, paperLimit);
}
