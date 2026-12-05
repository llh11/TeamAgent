import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 150_000,
  use: {
    baseURL: 'http://127.0.0.1:38240',
    channel: process.env.TEAMAGENT_E2E_CHROME === '1' ? 'chrome' : undefined,
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'python ../../scripts/run_e2e_hub.py',
    url: 'http://127.0.0.1:38240/health',
    timeout: 150_000,
  },
})
