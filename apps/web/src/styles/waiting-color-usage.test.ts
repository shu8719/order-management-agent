// 黄色・オレンジの token は「確認待ち」だけに使う (design-system 5.2)。token の定義は E2E が検査し、
// ここは、画面の CSS がそれ以外の用途 (注意書き・取り込みの注記など) に使っていないかを検査する。

// src 配下の CSS の中身 (token の定義の CSS は除く)。キーは src からの相対パス
const sources = Object.fromEntries(
  Object.entries(
    import.meta.glob<string>(['../**/*.css', '!../styles/tokens/**'], {
      query: '?raw',
      import: 'default',
      eager: true,
    }),
  ).map(([path, css]) => [path.replace('../', ''), css]),
);

/** `--s-color-warning*` を使ってよい画面の CSS (src からの相対パス)。確認待ちの意味のものだけ足す */
const allowedWarningUsers: readonly string[] = [];

/** 確認待ちではない画面 (品番マスタと在庫) は、確認待ちの色を一切使わない */
const noWaitingColorDirs = ['app/master/'];

describe('黄色・オレンジの token は確認待ちだけ', () => {
  const files = Object.keys(sources);

  it('CSS を読めている', () => {
    expect(files).toContain('app/office/OfficeRoom.css');
  });

  it('--s-color-warning* を参照する CSS は、許可した確認待ちの画面だけ', () => {
    const users = files.filter((file) => /--s-color-warning/.test(sources[file] ?? ''));
    expect(users.filter((file) => !allowedWarningUsers.includes(file))).toEqual([]);
  });

  it('品番マスタと在庫の CSS は、確認待ちの色 (warning・state-waiting・highlight) を使わない', () => {
    const users = files
      .filter((file) => noWaitingColorDirs.some((dir) => file.startsWith(dir)))
      .filter((file) => /--s-color-(warning|state-waiting|highlight)/.test(sources[file] ?? ''));
    expect(users).toEqual([]);
  });
});
