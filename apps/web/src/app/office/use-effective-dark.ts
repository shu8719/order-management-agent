import { useSyncExternalStore } from 'react';
import { useAppState } from '../app-state';

const query = '(prefers-color-scheme: dark)';

function subscribe(onChange: () => void): () => void {
  const media = window.matchMedia?.(query);
  media?.addEventListener('change', onChange);
  return () => media?.removeEventListener('change', onChange);
}

function osPrefersDark(): boolean {
  return window.matchMedia?.(query).matches ?? false;
}

/** いま効いている配色が Dark か。テーマの選択 (system・light・dark) と OS の設定から求め、OS の変化にも追従する。 */
export function useEffectiveDark(): boolean {
  const { theme } = useAppState();
  const os = useSyncExternalStore(subscribe, osPrefersDark, () => false);
  return theme === 'dark' || (theme === 'system' && os);
}
