import { useState } from 'react';
import { forbiddenMessageOf } from '../shared/ui/forbidden-message';

/**
 * 保存の進み具合。保存が済むと「保存しました」と知らせる。
 * 役割が足りず断られた (403) ときは、error に「この操作の権限がありません」を入れる
 */
export function useSaving() {
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [error, setError] = useState('');
  async function save(task: () => Promise<void>) {
    setState('saving');
    setError('');
    try {
      await task();
      setState('saved');
    } catch (caught) {
      setState('idle');
      setError(forbiddenMessageOf(caught));
    }
  }
  return {
    saving: state === 'saving',
    saved: state === 'saved',
    error,
    save,
    /** 値を変えたら「保存しました」を消す */
    edited: () => setState('idle'),
  };
}
