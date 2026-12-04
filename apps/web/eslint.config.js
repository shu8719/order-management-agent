// @ts-check
import eslint from '@eslint/js';
import { defineConfig, globalIgnores } from 'eslint/config';
import jsxA11y from 'eslint-plugin-jsx-a11y';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default defineConfig([
  globalIgnores([
    'dist',
    'dist-admin',
    'playwright-report',
    'test-results',
    'coverage',
    '.claude',
    'src/app/shared/contract',
  ]),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [eslint.configs.recommended, tseslint.configs.recommended, tseslint.configs.stylistic],
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    extends: [
      reactHooks.configs.flat['recommended-latest'],
      reactRefresh.configs.vite,
      jsxA11y.flatConfigs.strict,
    ],
    languageOptions: {
      globals: globals.browser,
    },
    rules: {
      complexity: ['error', { max: 5 }],
      'no-restricted-globals': ['error', { name: 'Date', message: '時刻は Temporal で扱う。' }],
      'no-restricted-syntax': [
        'error',
        {
          selector: 'ExportDefaultDeclaration',
          message: 'コンポーネントと関数は名前付き export にする。',
        },
      ],
    },
  },
  {
    files: ['src/**/*.test.{ts,tsx}', 'src/test/**'],
    rules: {
      // テストの中で境界値の日時を作るために Date を使ってよい
      'no-restricted-globals': 'off',
    },
  },
  {
    files: ['src/app/*/**/*.{ts,tsx}'],
    ignores: ['src/app/shared/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^\\.\\./(?!app-state$|shared/|\\.\\./assets/)',
              message:
                'feature は app-state.tsx と shared/ (と src/assets/ の素材) にだけ依存する。',
            },
          ],
        },
      ],
    },
  },
  {
    // テストは、アプリ全体を描画する補助 (src/test/) も使ってよい
    files: ['src/app/*/**/*.test.{ts,tsx}'],
    ignores: ['src/app/shared/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^\\.\\./(?!app-state$|shared/|\\.\\./(test|assets)/)',
              message:
                'feature は app-state.tsx と shared/ にだけ依存する (テストは src/test/ も可)。',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['src/app/shared/**/*.{ts,tsx}'],
    ignores: ['src/app/shared/domain/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^\\.\\./\\.\\./',
              message: 'shared/ は app-state.tsx と feature に依存しない。',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['src/app/shared/domain/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^\\.\\./\\.\\./',
              message: 'shared/ は app-state.tsx と feature に依存しない。',
            },
            { regex: '^react(-dom)?(/|$)', message: 'shared/domain/ は React に依存しない。' },
          ],
        },
      ],
    },
  },
  {
    // shared/ のテストも、テスト用の補助 (src/test/) を使ってよい
    files: ['src/app/shared/**/*.test.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^\\.\\./\\.\\./(?!(\\.\\./)*test/)',
              message:
                'shared/ は app-state.tsx と feature に依存しない (テストは src/test/ も可)。',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['*.{js,mjs,ts}', 'e2e/**/*.ts'],
    languageOptions: {
      globals: globals.node,
    },
  },
]);
