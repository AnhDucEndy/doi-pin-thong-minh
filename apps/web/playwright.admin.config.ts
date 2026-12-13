import { defineConfig } from '@playwright/test';
import auth from './playwright.auth.config';
export default defineConfig({
  ...auth, testDir: './e2e-admin', testMatch: 'admin.spec.ts', timeout: 45_000,
  outputDir: '.cache/admin-browser/first/artifacts',
  reporter: [['line'], ['json', { outputFile: '.cache/admin-browser/first/results.json' }]],
  use: { ...auth.use, baseURL: 'http://127.0.0.1:5181' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5181 --strictPort', url: 'http://127.0.0.1:5181', reuseExistingServer: false },
});
