import { useAppDispatch, useAppState } from '../app-state';
import type { ThemePreference } from '../shared/domain/theme';
import { SegmentedControl } from '../shared/ui/SegmentedControl';

const options: readonly { value: ThemePreference; label: string }[] = [
  { value: 'system', label: 'OSに合わせる' },
  { value: 'light', label: 'ライト' },
  { value: 'dark', label: 'ダーク' },
];

export function ThemeControl() {
  const { theme } = useAppState();
  const dispatch = useAppDispatch();
  return (
    <SegmentedControl
      label="テーマ"
      value={theme}
      options={options}
      onChange={(value) => dispatch({ type: 'theme/changed', theme: value })}
    />
  );
}
