import { defineConfig } from '@playwright/test';
import auth from './playwright.auth.config';
import { randomUUID } from 'node:crypto';

const run = process.env.PW_COMPENSATION_RUN ??= randomUUID();
if (!/^[a-f0-9-]{36}$/.test(run)) throw Error('Invalid fixture run ID');
const output = '.cache/compensation-' + run;
export default defineConfig({
  ...auth, testDir: '.', testMatch: /e2e-(compensation|auth|refund|customer|technician|admin)\/.*\.spec\.ts$/,
  timeout: 45000, outputDir: output + '/artifacts',
  reporter: [['line'], ['json', {outputFile: output + '/results.json'}]],
  webServer: { ...auth.webServer, command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5179 --strictPort',
    url: 'http://127.0.0.1:5179', reuseExistingServer: false, env: { DEV_API_TARGET: 'http://127.0.0.1:1' } },
});
