import { defineConfig } from '@playwright/test';
import auth from './playwright.auth.config';

export default defineConfig({
  ...auth, testDir: './e2e-customer', testMatch: 'customer.spec.ts', timeout: 45_000,
  outputDir: '.cache/customer-browser/final/artifacts',
  reporter: [['line'], ['json', { outputFile: '.cache/customer-browser/final/results.json' }]],
  use: { ...auth.use, baseURL: 'http://127.0.0.1:5180' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5180 --strictPort', url: 'http://127.0.0.1:5180', reuseExistingServer: false },
});
