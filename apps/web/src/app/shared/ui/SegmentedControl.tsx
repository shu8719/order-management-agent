import { useId } from 'react';
import './SegmentedControl.css';

interface SegmentedControlProps<T extends string> {
  label: string;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}

/** radio の集まり (fieldset と legend)。矢印キーで選べるのはネイティブの振る舞い。 */
export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
}: SegmentedControlProps<T>) {
  const name = useId();
  return (
    <fieldset className="segmented-control">
      <legend className="segmented-control-legend">{label}</legend>
      <div className="segmented-control-options">
        {options.map((option) => (
          <label key={option.value} className="segmented-control-option">
            <input
              className="segmented-control-input"
              type="radio"
              name={name}
              value={option.value}
              checked={option.value === value}
              onChange={() => onChange(option.value)}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
