import { defineConfig, devices } from "@playwright/test";

import { STACK_SITE, stackEnvFile } from "./tests/e2e/stack/stack";

stackEnvFile();

export default defineConfig({
  testDir: "tests/e2e/stack",
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  timeout: 180_000,
  workers: 1,
  use: {
    baseURL: STACK_SITE,
    locale: "en-US",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
