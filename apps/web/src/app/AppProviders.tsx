import { domAnimation, LazyMotion, MotionConfig } from 'motion/react';
import type { ReactNode } from 'react';
import { AppStateProvider } from './app-state';
import type { DataSource } from './shared/data/data-source';
import { DataSourceProvider } from './shared/data/data-source-context';

interface AppProvidersProps {
  dataSource: DataSource;
  children: ReactNode;
}

/**
 * アプリの根元に置くもの。
 * - データの入口 (架空データ版か本物版)
 * - アプリの状態 (Context と useReducer)
 * - Motion: 動きを減らす設定に従い (reducedMotion="user")、読み込みは domAnimation に絞る。
 *   strict にして、全部入りの motion.* を使うと throw させる (要素は m.* を使う)。
 */
export function AppProviders({ dataSource, children }: AppProvidersProps) {
  return (
    <DataSourceProvider dataSource={dataSource}>
      <AppStateProvider>
        <MotionConfig reducedMotion="user">
          <LazyMotion features={domAnimation} strict>
            {children}
          </LazyMotion>
        </MotionConfig>
      </AppStateProvider>
    </DataSourceProvider>
  );
}
