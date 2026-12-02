import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/styles.css';
import { App } from './app/App';

const root = document.getElementById('root');
if (!root) throw new Error('#root が見つからない');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// 見出し・ボタン・係名などの丸ゴシック。外部 CDN から読まず、アプリに同梱する (500 / 700 / 800 だけ)。
// 日本語は unicode-range で 100 以上の @font-face に分かれ、CSS だけで数百 KB になるので、
// 最初の描画を止めないよう別の CSS に分けて後から読む (font-display: swap で、読むまでは OS のゴシック)。
void import('@fontsource/m-plus-rounded-1c/500.css');
void import('@fontsource/m-plus-rounded-1c/700.css');
void import('@fontsource/m-plus-rounded-1c/800.css');
