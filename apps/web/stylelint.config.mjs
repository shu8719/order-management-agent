/**
 * CSS のガードレール。
 * - Baseline newly available を plugin/use-baseline で検査する (.browserslistrc と同じ方針)
 * - 論理プロパティ・論理キーワード・論理単位を強制する
 * - 生の値は src/styles/tokens/primitives.css に閉じ、他では Semantic token (var(--s-*)) を使う
 * - disable コメントには "-- 理由" を必須にする
 * @type {import('stylelint').Config}
 */
export default {
  extends: ['stylelint-config-standard'],
  plugins: [
    'stylelint-plugin-use-baseline',
    'stylelint-declaration-strict-value',
    'stylelint-plugin-logical-css',
  ],
  ignoreFiles: ['dist/**', 'node_modules/**'],
  reportDescriptionlessDisables: true,
  reportNeedlessDisables: true,
  reportInvalidScopeDisables: true,
  rules: {
    // Baseline 外の機能は @supports (<その機能>) { } で包む。包むと plugin が block 内を免除する
    'plugin/use-baseline': [true, { available: 'newly' }],

    // !important は禁止。utilities layer が上位なので layer の順序で勝てる
    'declaration-no-important': true,

    // 物理プロパティ・方向キーワード・単位ではなく論理指定を強制する
    'logical-css/require-logical-properties': true,
    'logical-css/require-logical-keywords': true,
    'logical-css/require-logical-units': true,

    // tokens/ の外での Primitive token (--p-*) 直参照を止める
    'declaration-property-value-disallowed-list': [
      { '/.*/': ['/var\\(--p-/'] },
      {
        message: 'Primitive token (--p-*) を直接参照せず、Semantic token (var(--s-*)) を使う',
      },
    ],

    // 生の色値を止める。token 経由 (var(--s-*)) と、token を引数にした color-mix() などは通る
    'color-no-hex': true,
    'color-named': 'never',
    'function-disallowed-list': [
      'rgb',
      'rgba',
      'hsl',
      'hsla',
      'hwb',
      'lab',
      'lch',
      'oklab',
      'oklch',
      'color',
    ],

    // 寸法と文字は Semantic token 経由のみ
    'scale-unlimited/declaration-strict-value': [
      [
        '/^(?!--).*color$/',
        'fill',
        'stroke',
        'gap',
        'row-gap',
        'column-gap',
        '/^padding/',
        '/^margin(?!-trim$)/',
        '/radius$/',
        'font-family',
        'font-size',
        'line-height',
      ],
      {
        ignoreValues: {
          '': ['inherit', 'initial', 'unset', 'revert', 'revert-layer', '0', 'auto', 'none'],
          // hash の key は上の property の pattern と同じ文字列にする (plugin はその key だけを見る)。
          // system color (forced-colors で状態を表す) は生の値ではなく OS の配色の参照
          '/^(?!--).*color$/': [
            'inherit',
            'initial',
            'unset',
            'revert',
            'revert-layer',
            'currentcolor',
            'transparent',
            '/^(Highlight|HighlightText|Canvas|CanvasText|ButtonBorder|GrayText)$/i',
          ],
          fill: ['currentcolor', 'none'],
          stroke: ['currentcolor', 'none'],
          'line-height': ['normal'],
        },
        message:
          'Semantic token (var(--s-*)) を使う。生の値は src/styles/tokens/primitives.css にだけ書ける',
      },
    ],

    // この repo の都合で standard から変える
    'import-notation': 'string', // styles.css の @import は文字列で書く (Vite が解決する)
    'no-empty-source': null, // 書き始めの空のコンポーネント CSS を許す
    'custom-property-empty-line-before': null,
  },
  overrides: [
    {
      files: ['src/styles/tokens/primitives.css'],
      rules: {
        'scale-unlimited/declaration-strict-value': null,
        'declaration-property-value-disallowed-list': null,
        'color-no-hex': null,
        'color-named': null,
        'function-disallowed-list': null,
      },
    },
    {
      files: ['src/styles/tokens/semantic.css'],
      rules: {
        'scale-unlimited/declaration-strict-value': null,
        'declaration-property-value-disallowed-list': null,
      },
    },
    {
      files: ['src/styles/utilities.css'],
      rules: {
        'scale-unlimited/declaration-strict-value': null,
      },
    },
  ],
};
