import { defineConfig } from "vitest/config";

// エミュレータ1つを共有するので、ファイルもテストも順に流す。
export default defineConfig({
  test: {
    environment: "node",
    include: ["rules.test.ts"],
    fileParallelism: false,
    testTimeout: 30_000,
    hookTimeout: 30_000,
  },
});
