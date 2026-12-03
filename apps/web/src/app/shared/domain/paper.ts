import type { OrderSummary } from '../data/data-source';
import { agentIds, type AgentId } from './agent-state';

// オフィスの机の上に置く紙 (注文書)。紙の置き場所は見た目だけのもので、係の状態の計算には使わない。

/** 紙を置く場所。5 つの係の机と、課長の机の「確認待ちの箱」。 */
export type DeskId = AgentId | 'manager';

/** 処理の順に並べた机。紙はこの順に机から机へ移る。 */
export const deskIds: readonly DeskId[] = [...agentIds, 'manager'];

/** 1 つの机の上に見せる紙の枚数の上限。それより多い分は吹き出しの「ほか N 件」に任せる。 */
export const paperLimit = 3;

const atStageDesk: ReadonlySet<OrderSummary['status']> = new Set([
  'queued',
  'processing',
  'needs_review',
]);

/** 紙を置く机。確定・差し戻し・失敗の注文の紙は置かない (null)。 */
export function paperDesk(summary: OrderSummary): DeskId | null {
  if (summary.status === 'awaiting_approval') return 'manager';
  if (!atStageDesk.has(summary.status) || summary.stage === 'done') return null;
  return summary.stage;
}

/** from から to へ移るときに、紙が順に経由する机 (飛ばした机)。隣の机や、前の机へ戻るときは経由しない。 */
export function deskRoute(from: DeskId, to: DeskId): DeskId[] {
  const start = deskIds.indexOf(from);
  const end = deskIds.indexOf(to);
  return end > start + 1 ? deskIds.slice(start + 1, end) : [];
}
