import { createContext, use, useEffect, useReducer, type Dispatch, type ReactNode } from 'react';
import { parseThemePreference, themeStorageKey, type ThemePreference } from './shared/domain/theme';

interface AppState {
  readonly theme: ThemePreference;
}

interface Action {
  readonly type: 'theme/changed';
  readonly theme: ThemePreference;
}

function reducer(state: AppState, action: Action): AppState {
  switch (action.type) {
    case 'theme/changed':
      return { ...state, theme: action.theme };
  }
}

function readStoredTheme(): ThemePreference {
  try {
    return parseThemePreference(localStorage.getItem(themeStorageKey));
  } catch {
    return 'system';
  }
}

function init(): AppState {
  return { theme: readStoredTheme() };
}

// 選んだ配色を、html の data-theme (theme.css が color-scheme に写す) と localStorage に同期させる。
// system のときはどちらも消し、OS の設定に従わせる。
function syncTheme(theme: ThemePreference) {
  const root = document.documentElement;
  if (theme === 'system') delete root.dataset['theme'];
  else root.dataset['theme'] = theme;
  try {
    if (theme === 'system') localStorage.removeItem(themeStorageKey);
    else localStorage.setItem(themeStorageKey, theme);
  } catch {
    // 保存できない (サイトのデータを止めている) ときも、表示には反映する
  }
}

const StateContext = createContext<AppState | null>(null);
const DispatchContext = createContext<Dispatch<Action> | null>(null);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, init);

  useEffect(() => {
    syncTheme(state.theme);
  }, [state.theme]);

  return (
    <StateContext value={state}>
      <DispatchContext value={dispatch}>{children}</DispatchContext>
    </StateContext>
  );
}

// eslint-disable-next-line react-refresh/only-export-components -- Provider と対になる読み出しの hook
export function useAppState(): AppState {
  const state = use(StateContext);
  if (!state) throw new Error('AppStateProvider の外で使っている');
  return state;
}

// eslint-disable-next-line react-refresh/only-export-components -- Provider と対になる更新の hook
export function useAppDispatch(): Dispatch<Action> {
  const dispatch = use(DispatchContext);
  if (!dispatch) throw new Error('AppStateProvider の外で使っている');
  return dispatch;
}
