import { useSyncExternalStore } from 'react';

export const motionPausedStorageKey = 'juhacchu-ai:motion-paused';

// 保存できない (サイトのデータを止めている) ときのために、メモリにも持つ
let memory = false;
const listeners = new Set<() => void>();

function read(): boolean {
  try {
    const stored = localStorage.getItem(motionPausedStorageKey);
    if (stored !== null) return stored === 'true';
  } catch {
    // メモリの値を使う
  }
  return memory;
}

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  window.addEventListener('storage', onChange);
  return () => {
    listeners.delete(onChange);
    window.removeEventListener('storage', onChange);
  };
}

function toggle() {
  memory = !read();
  try {
    localStorage.setItem(motionPausedStorageKey, String(memory));
  } catch {
    // 保存できなくても、その場の表示には反映する
  }
  listeners.forEach((listener) => listener());
}

/** 「動きを止める」の状態と切り替え。localStorage に覚え、次に開いたときも同じにする。 */
export function useMotionPaused(): readonly [paused: boolean, toggle: () => void] {
  const paused = useSyncExternalStore(subscribe, read, () => false);
  return [paused, toggle];
}
