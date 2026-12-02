import { useState } from 'react';

/** 保存の進み具合。保存が済むと「保存しました」と知らせる */
export function useSaving() {
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle');
  async function save(task: () => Promise<void>) {
    setState('saving');
    try {
      await task();
      setState('saved');
    } catch (error) {
      setState('idle');
      throw error;
    }
  }
  return {
    saving: state === 'saving',
    saved: state === 'saved',
    save,
    /** 値を変えたら「保存しました」を消す */
    edited: () => setState('idle'),
  };
}
