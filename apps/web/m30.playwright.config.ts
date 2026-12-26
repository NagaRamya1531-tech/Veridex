import { defineConfig } from "@playwright/test";

export default defineConfig({
  testMatch: "evidence-reader.spec.ts",
  workers: 1,
  timeout: 30000,
  use: { baseURL: "http://127.0.0.1:4179", trace: "retain-on-failure" },
  webServer: {
    command:
      "node_modules/.bin/vite preview --host 127.0.0.1 --port 4179 --strictPort",
    url: "http://127.0.0.1:4179/showcase",
    reuseExistingServer: false,
    timeout: 20000,
  },
});
