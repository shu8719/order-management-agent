import { act, renderHook } from '@testing-library/react';
import { motionPausedStorageKey, useMotionPaused } from './use-motion-paused';

describe('useMotionPaused', () => {
  beforeEach(() => localStorage.clear());

  it('既定では止めていない', () => {
    const { result } = renderHook(() => useMotionPaused());
    expect(result.current[0]).toBe(false);
  });

  it('切り替えを localStorage に覚え、次に開いたときも同じ', () => {
    const first = renderHook(() => useMotionPaused());
    act(() => first.result.current[1]());
    expect(first.result.current[0]).toBe(true);
    expect(localStorage.getItem(motionPausedStorageKey)).toBe('true');
    first.unmount();
    const second = renderHook(() => useMotionPaused());
    expect(second.result.current[0]).toBe(true);
    act(() => second.result.current[1]());
    expect(second.result.current[0]).toBe(false);
  });

  it('localStorage が使えなくても、その場の切り替えは効く', () => {
    const getItem = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    const { result } = renderHook(() => useMotionPaused());
    expect(result.current[0]).toBe(false);
    act(() => result.current[1]());
    expect(result.current[0]).toBe(true);
    getItem.mockRestore();
    setItem.mockRestore();
  });
});
