import { useState } from 'react';
import { forbiddenMessageOf } from '../shared/ui/forbidden-message';

/**
 * 保存の進み具合。保存が済むと「保存しました」と知らせる。
 * 断られたときは、error に messageOf の文を入れる (既定は、役割が足りない (403) ときの
 * 「この操作の権限がありません」。ほかの失敗は投げ直す)
 */
export function useSaving(messageOf: (error: unknown) => string = forbiddenMessageOf) {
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
      setError(messageOf(caught));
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
