import { defineConfig } from '@playwright/test';

// Fixture-only browser checks. Every /v1 request is intercepted by the spec.
export default defineConfig({
  testDir: './e2e-auth', testMatch: 'auth-shell.spec.ts', workers: 1, retries: 0,
  outputDir: '.cache/auth-browser/artifacts',
  reporter: [['line'], ['json', { outputFile: '.cache/auth-browser/results.json' }]],
  use: { baseURL: 'http://127.0.0.1:5179', browserName: 'chromium', channel: 'msedge', headless: true },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5179 --strictPort', url: 'http://127.0.0.1:5179', reuseExistingServer: false },
});
