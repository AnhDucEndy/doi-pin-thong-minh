import { defineConfig } from '@playwright/test';
import auth from './playwright.auth.config';
export default defineConfig({
  ...auth, testDir: './e2e-technician', testMatch: 'technician.spec.ts', timeout: 45_000,
  outputDir: '.cache/technician-browser/first/artifacts',
  reporter: [['line'], ['json', { outputFile: '.cache/technician-browser/first/results.json' }]],
  use: { ...auth.use, baseURL: 'http://127.0.0.1:5182' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5182 --strictPort', url: 'http://127.0.0.1:5182', reuseExistingServer: false },
});
