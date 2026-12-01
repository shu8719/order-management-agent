# スタイルガイド

## ファイル構造

```
src/
├── main.tsx                 エントリポイント (createRoot と StrictMode)
└── app/
    ├── App.tsx              ルートコンポーネント
    ├── app-state.tsx        アプリの状態 (Provider、reducer、hook)
    ├── shared/              feature に依存しないもの
    │   ├── domain/          ドメインモデル (React に依存しない)
    │   │   └── <model>.ts
    │   ├── ui/              presentational component
    │   │   ├── <Component>.tsx
    │   │   └── <Component>.css
    │   └── <concern>/       1つの関心のまとまり (カスタムフックなど)
    │       └── <concern>.ts
    └── <feature>/           画面の領域ごとのまとまり
        ├── <Feature>.tsx    feature の入口のコンポーネント
        ├── <Feature>.css
        └── <Component>.tsx  この feature に依存するコンポーネント
```

- 関心が分かれたら、別の feature にする。
- 1ファイルには1つの概念を置く。迷ったら、ファイルが小さくなるほうを選ぶ。
- コンポーネントのファイル名は PascalCase、それ以外 (hook、domain、state) は kebab-case にする。単体テストは同じ場所に `<name>.test.ts(x)` で置く。
- export は名前付き export にする (`export default` は使わない)。
- `shared/domain/` には、アプリが扱う業務の概念と規則を、型と純粋関数で書く。React を import しない。保存の形式や表示のための変換は、ドメインモデルに含めない。
- `<concern>` には関心の名前を付ける。`hooks` や `utils` のようなコードの種類の名前は付けない。
- 依存の向き (feature → `app-state.tsx` / `shared/`、`shared/` → `shared/` のみ) は ESLint の `no-restricted-imports` が検査する。

## 状態管理

- アプリの状態は、すべて `app-state.tsx` に置く。状態の形と更新は `useReducer` の reducer で書き、Context で配る。値の型と計算には `shared/domain/` を使う。
- 状態を読む hook (`useAppState`) と、更新を送る hook (`useAppDispatch`) を分けて export する。更新だけするコンポーネントが、状態の変化で再描画されないようにするため。
- 状態から計算できる値は state に持たず、描画中に `shared/domain/` の関数で計算する。
- 開閉やホバーのように表示にだけ関わる状態は、presentational component 自身の `useState` に置く。
- 外部の状態管理ライブラリ (Redux、Zustand など) は入れない。

```tsx
// app-state.tsx
import { createContext, use, useReducer, type Dispatch, type ReactNode } from 'react';
import { removeItem, type Item } from './shared/domain/item';

interface AppState {
  readonly items: readonly Item[];
}

type Action = { type: 'item/removed'; id: string };

function reducer(state: AppState, action: Action): AppState {
  switch (action.type) {
    case 'item/removed':
      return { ...state, items: removeItem(state.items, action.id) };
  }
}

const StateContext = createContext<AppState | null>(null);
const DispatchContext = createContext<Dispatch<Action> | null>(null);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  return (
    <StateContext value={state}>
      <DispatchContext value={dispatch}>{children}</DispatchContext>
    </StateContext>
  );
}

export function useAppState(): AppState {
  const state = use(StateContext);
  if (!state) throw new Error('AppStateProvider の外で使っている');
  return state;
}

export function useAppDispatch(): Dispatch<Action> {
  const dispatch = use(DispatchContext);
  if (!dispatch) throw new Error('AppStateProvider の外で使っている');
  return dispatch;
}
```

## 永続化

- 保存先には localStorage を使う。
- localStorage から読んだ値は、パースして形式を検証してから使う。読み込みは `useReducer` の初期化関数 (第3引数) で 1 回だけ行う。
- 保存は、状態の変化に合わせて外部 (localStorage) を同期させる処理なので、`useEffect` で行う。

## コンポーネント

コンポーネントは、目的によって2つの役割に分ける。

- Feature component: `useAppState` / `useAppDispatch` で状態を読み書きするコンポーネント。必要な状態を読み、利用者の操作に応じて action を送る。
- Presentational component: props で受け取ったデータを表示し、利用者の操作を `on<Event>` の props (コールバック) で親へ通知するコンポーネント。`app-state.tsx` を import しない。

Feature component は、状態を presentational component の props へ渡し、presentational component から通知された操作を action にして送る。

```tsx
// item-list/ItemList.tsx (feature component)
import { useAppDispatch, useAppState } from '../app-state';
import { ItemRow } from '../shared/ui/ItemRow';

export function ItemList() {
  const { items } = useAppState();
  const dispatch = useAppDispatch();
  return (
    <ul className="item-list">
      {items.map((item) => (
        <ItemRow
          key={item.id}
          item={item}
          onRemove={() => dispatch({ type: 'item/removed', id: item.id })}
        />
      ))}
    </ul>
  );
}

// shared/ui/ItemRow.tsx (presentational component)
import type { Item } from '../domain/item';
import './ItemRow.css';

interface ItemRowProps {
  item: Item;
  onRemove: () => void;
}

export function ItemRow({ item, onRemove }: ItemRowProps) {
  return (
    <li className="item-row">
      <span>{item.name}</span>
      <button type="button" onClick={onRemove}>
        Remove
      </button>
    </li>
  );
}
```

## CSS

- コンポーネントの CSS は、同じ名前の `.css` ファイルに書き、コンポーネントの `.tsx` で `import './<Component>.css'` する。中身は `@layer components { }` で包む。
- Vite で import した CSS はコンポーネントに閉じず、画面全体に効く。セレクタは、コンポーネントのルート要素に付けた、コンポーネント名の kebab-case のクラス (`ItemRow` なら `.item-row`) から始める。
- `style` 属性 (props の `style`) は、状態から決まる custom property を渡すとき (`style={{ '--heat': ratio }}`) だけに使い、見た目の値を直接書かない。
- CSS-in-JS や Tailwind は使わない。
