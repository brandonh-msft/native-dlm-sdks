import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    coverage: {
      include: ["src/index.ts"],
      reporter: ["text", "lcov", "json-summary"],
      thresholds: { lines: 80, statements: 80, branches: 80, functions: 80 },
    },
  },
});
