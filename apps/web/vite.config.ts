import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// 本物版 (VITE_DATA_SOURCE=live) は API を同じ場所の /api で呼ぶ。dev server は /api を手元の
// backend の api (scripts/dev.py の :8000。api は /api の下に置かれる) へ中継する。
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: true,
  },
});
