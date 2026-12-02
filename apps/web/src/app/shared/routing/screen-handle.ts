/** ルートの handle に持たせる、画面の情報。上部の帯が画面名を出すのに使う。 */
export interface ScreenHandle {
  readonly title: string;
}

export function isScreenHandle(handle: unknown): handle is ScreenHandle {
  return (
    typeof handle === 'object' &&
    handle !== null &&
    'title' in handle &&
    typeof handle.title === 'string'
  );
}

/** 一致したルートのうち、いちばん内側の画面名を返す。 */
export function screenTitle(matches: readonly { readonly handle: unknown }[]): string | null {
  for (const { handle } of [...matches].reverse()) {
    if (isScreenHandle(handle)) return handle.title;
  }
  return null;
}
