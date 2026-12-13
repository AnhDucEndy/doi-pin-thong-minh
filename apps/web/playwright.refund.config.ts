import { defineConfig } from '@playwright/test';
import auth from './playwright.auth.config';
export default defineConfig({ ...auth, testDir: './e2e-refund', testMatch: 'refund.spec.ts', timeout: 45000,
  outputDir: '.cache/b4-refund/artifacts', reporter: [['line'], ['json', { outputFile: '.cache/b4-refund/results.json' }]],
  use: { ...auth.use, baseURL: 'http://127.0.0.1:5183' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5183 --strictPort', url: 'http://127.0.0.1:5183', reuseExistingServer: false } });
