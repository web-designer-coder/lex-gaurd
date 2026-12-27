import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './browser',
  testMatch: '**/*.e2e.ts',
  outputDir: '../.local/browser-results',
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  use: {
    actionTimeout: 8000,
    baseURL: 'http://localhost:15173',
    viewport: { width: 1366, height: 850 },
    reducedMotion: 'reduce',
    screenshot: 'only-on-failure',
    launchOptions: { args: ['--enable-unsafe-swiftshader'] },
  },
})
