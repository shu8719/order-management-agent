# ベストプラクティス

## Effect

- `useEffect` は、React の外にあるもの (localStorage、`matchMedia`、DOM の命令的な API、タイマー) と同期させるときだけ使う。props や state から計算できる値を、Effect で state に入れ直さない。
- 利用者の操作で起きる処理は、Effect ではなくイベントハンドラに書く。
- Effect の中で最新の props / state を読みたいが、その値の変化では Effect を再実行したくないときは、`useEffectEvent` で包んだ関数から読む。依存配列から値を外して lint を黙らせない。
- 外部のストアやブラウザの値 (`matchMedia` など) を購読するときは `useSyncExternalStore` を使う。
- 描画の前に DOM を読み書きする必要があるとき (`<select>` の値を入れる、要素の大きさを測る) だけ `useLayoutEffect` を使う。
- `useMemo` / `useCallback` / `memo` は、計測して遅いと分かったときだけ使う。

## ref

- DOM の要素は `useRef` と `ref` 属性で受け取る。React 19 では `ref` は普通の props として渡せるので、`forwardRef` は使わない。
- `showPopover()` や `showModal()` のような要素の命令的な API は、イベントハンドラの中で `ref.current` から呼ぶ。

## View Transitions

- 状態の更新に合わせた View Transitions は、React の `<ViewTransition>` で包み、更新を `startTransition` の中で行う。React が `document.startViewTransition` を呼ぶので、自分で `document.startViewTransition` と `flushSync` を組み合わせない。
- 動きの種類は `<ViewTransition>` の `enter` / `exit` / `update` / `default` に付けたクラス名と、CSS の `::view-transition-*` で書く (CSS は `@layer components { }` の中)。
- リストの項目は、`key` ごとに `<ViewTransition>` で包むと、並び替えで項目が移動する。

```tsx
import { startTransition, ViewTransition } from 'react';

function onSort(key: SortKey) {
  startTransition(() => dispatch({ type: 'options/sorted', key }));
}

{
  options.map((option) => (
    <ViewTransition key={option.id}>
      <OptionCard option={option} />
    </ViewTransition>
  ));
}
```

## グリッド

- キーボードで操作するグリッドは、`<table>` に `role="grid"` を付け、WAI-ARIA APG の Grid パターン (roving tabindex、矢印キー / Home / End、Shift + 矢印での範囲選択、`aria-selected`) に従って書く。
- 次にフォーカスするセルや選択範囲の計算は、`shared/` の純粋関数にして単体テストで確かめる。キーイベントとフォーカスの移動は、それを使うカスタムフックにまとめる。

## フォーム

- フォームは `<form>` とネイティブのフォーム部品で書き、部品は制御コンポーネント (`value` / `checked` と `onChange`) にする。値は `app-state.tsx` の状態か、フォームのコンポーネントの `useState` に置く。
- 送信は `<form onSubmit>` で受けて `event.preventDefault()` する。サーバーへ送る処理が無いので、`action` / `useActionState` は使わない。
- 検証の規則は `shared/domain/` の純粋関数に書き、エラーの文言を返させる。表示側では `aria-invalid` と、エラー文言の要素を指す `aria-describedby` を付け、見た目には `:user-invalid` を使う。ネイティブの `required` などの属性も併せて付ける。
- フォームのライブラリ (React Hook Form など) は入れない。

### customizable select

- `<selectedcontent>` を入れた select は、`value` と `onChange` を受け取るコンポーネントで包む。
- 選択は select の `value` / `onChange` で制御する (制御コンポーネント)。option に `selected` を付けない。React 19.3 と Chromium 158 で、初期値と変更が `<selectedcontent>` に映り、DOM の入れ子の警告が出ないことを確かめてある。
- `<selectedcontent>` の JSX の型は `src/html-elements.d.ts` で足している。@types/react に無い新しい要素を使うときは、ここに足す。
- `appearance: base-select` は、このコンポーネントの CSS に書き、`@supports` で包む。

```tsx
import './CustomSelect.css';

interface CustomSelectProps {
  label: string;
  value: string;
  options: readonly string[];
  onChange: (value: string) => void;
}

export function CustomSelect({ label, value, options, onChange }: CustomSelectProps) {
  return (
    <label className="custom-select">
      {label}
      <select value={value} onChange={(event) => onChange(event.currentTarget.value)}>
        <button type="button">
          <selectedcontent></selectedcontent>
        </button>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}
```

```css
/* CustomSelect.css */
@layer components {
  @supports (appearance: base-select) and selector(::picker(select)) {
    .custom-select :is(select, ::picker(select)) {
      appearance: base-select;
    }
  }
}
```

### segmented control

- radio は、`value` と `onChange` を受け取るコンポーネントで包み、`<fieldset>` と `<legend>` でまとめる。
- 選択は `checked` で示し、変更は `onChange` で親へ通知する。
- radio の `name` は、`useId()` で作る。

```tsx
import { useId } from 'react';

interface SegmentedControlProps<T extends string> {
  label: string;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}

export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
}: SegmentedControlProps<T>) {
  const name = useId();
  return (
    <fieldset className="segmented-control">
      <legend>{label}</legend>
      {options.map((option) => (
        <label key={option.value}>
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={option.value === value}
            onChange={() => onChange(option.value)}
          />
          {option.label}
        </label>
      ))}
    </fieldset>
  );
}
```

## テスト

- コンポーネントは Testing Library の `render` で描画し、`screen.getByRole` / `getByLabelText` で要素を取る。
- 操作は `userEvent.setup()` の `user.click` / `user.type` / `user.keyboard` で起こし、`await` する。
- `app-state.tsx` を使うコンポーネントは、`AppStateProvider` で包んで描画する。reducer と `shared/domain/` の関数は、React を描画せずに直接テストする。
- jsdom は CSS のレイアウト (Container Queries、Anchor Positioning、`@starting-style` など) を計算しない。見た目と動きは `pnpm test:e2e` と Chrome DevTools MCP で確かめる。
