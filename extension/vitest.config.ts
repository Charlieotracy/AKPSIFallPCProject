import { defineConfig } from "vitest/config";
import { WxtVitest } from "wxt/testing/vitest-plugin";

export default defineConfig({
  // vitest 3 bundles its own vite types; WXT's plugin is typed against WXT's vite 7.
  // The plugin works at runtime, so only the type is bridged here.
  plugins: [WxtVitest() as unknown as never],
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.ts"],
  },
});
