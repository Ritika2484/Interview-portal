import { defineConfig, devices } from '@playwright/test'

const baseURL = 'http://127.0.0.1:5174'
const channel = process.env.PLAYWRIGHT_CHANNEL

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  workers: 2,
  use: { baseURL, trace: 'off', actionTimeout: 10_000 },
  projects: [{ name: channel ?? 'chromium', use: { ...devices['Desktop Chrome'], channel } }],
  webServer: { command: 'node ./node_modules/vite/bin/vite.js --port 5174', url: baseURL, reuseExistingServer: false, timeout: 30_000 },
})
