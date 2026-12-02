/** 画面が読む今の時刻。待ち時間や「直近 10 分」の計算に使い、テストでは固定する。 */
export interface Clock {
  now(): Temporal.Instant;
  /** 時刻を読み直す合図を購読する */
  subscribe(onTick: () => void): () => void;
}

const tickMs = 15_000;

/** 本物の時計。15 秒ごとに読み直す (待ち時間は分の単位なので、それより細かくしない)。 */
export const systemClock: Clock = {
  now: () => Temporal.Now.instant(),
  subscribe(onTick) {
    const id = setInterval(onTick, tickMs);
    return () => clearInterval(id);
  },
};

/** 止まった時計 (テスト用)。 */
export function fixedClock(iso: string): Clock {
  const instant = Temporal.Instant.from(iso);
  return { now: () => instant, subscribe: () => () => undefined };
}
