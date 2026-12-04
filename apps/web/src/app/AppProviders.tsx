import { LazyMotion, MotionConfig } from 'motion/react';
import type { ReactNode } from 'react';
import { AppStateProvider } from './app-state';
import type { DataSource } from './shared/data/data-source';
import { DataSourceProvider } from './shared/data/data-source-context';
import { systemClock, type Clock } from './shared/time/clock';
import { ClockProvider } from './shared/time/clock-context';

// 機能は domMax (layout アニメーションを含む。今の紙の移動は animate の x / y で domAnimation でも足りるが、
// 今後の layout 系の動きのために domMax を使う)。最初のバンドルを増やさないよう後から読む。
const loadMotionFeatures = () =>
  import('./shared/motion/motion-features').then((module) => module.motionFeatures);

interface AppProvidersProps {
  dataSource: DataSource;
  /** 今の時刻を読む時計。既定は本物の時計で、テストでは固定する */
  clock?: Clock;
  children: ReactNode;
}

/**
 * アプリの根元に置くもの。
 * - データの入口 (架空データ版か本物版) と時計
 * - アプリの状態 (Context と useReducer)
 * - Motion: 動きを減らす設定に従い (reducedMotion="user")、機能は LazyMotion で後から読む。
 *   strict にして、全部入りの motion.* を使うと throw させる (要素は m.* を使う)。
 */
export function AppProviders({ dataSource, clock = systemClock, children }: AppProvidersProps) {
  return (
    <DataSourceProvider dataSource={dataSource}>
      <ClockProvider clock={clock}>
        <AppStateProvider>
          <MotionConfig reducedMotion="user">
            <LazyMotion features={loadMotionFeatures} strict>
              {children}
            </LazyMotion>
          </MotionConfig>
        </AppStateProvider>
      </ClockProvider>
    </DataSourceProvider>
  );
}
