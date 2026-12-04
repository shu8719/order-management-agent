import { useState } from 'react';
import type { OrderSummary } from '../shared/data/data-source';
import { reviewAnnouncement } from './review-announcement';

interface Announcer {
  /** 比べる相手の確認待ち。最初の読み込みが終わるまで null */
  readonly seen: readonly OrderSummary[] | null;
  readonly text: string;
}

const sameOrders = (a: readonly OrderSummary[], b: readonly OrderSummary[]) =>
  a.length === b.length && a.every((order, index) => order.id === b[index]?.id);

const isCurrent = (state: Announcer, waiting: readonly OrderSummary[]) =>
  state.seen !== null && sameOrders(state.seen, waiting);

/**
 * 確認待ちが増えたときだけ変わる、読み上げ用の文。
 * 注文の要約が最初に届くまでは何も読み上げず、届いた時点の確認待ちは「もともとあったもの」として扱う。
 * 前提: 最初の (空でない) スナップショットを基準にする。新しく届いた注文は、確認待ちになる前に
 * 受付・読取などの段階を通るのが普通なので、基準の時点で確認待ちに入っていることは少ない。
 */
export function useReviewAnnouncement(loaded: boolean, waiting: readonly OrderSummary[]): string {
  const [state, setState] = useState<Announcer>({ seen: null, text: '' });
  if (loaded && !isCurrent(state, waiting)) {
    const text = state.seen ? reviewAnnouncement(state.seen, waiting) : null;
    setState({ seen: waiting, text: text ?? state.text });
  }
  return state.text;
}
