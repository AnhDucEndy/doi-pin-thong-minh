import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';

const root = path.resolve(import.meta.dirname, '..');
const output = path.join(root, '.cache', 'auth-test-' + Date.now());
await fs.mkdir(output, { recursive: true });
for (const name of ['api', 'navigation']) {
  const source = await fs.readFile(path.join(root, 'src', name + '.ts'), 'utf8');
  await fs.writeFile(path.join(output, name + '.mjs'), ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  }).outputText);
}
const { createApi, ApiError } = await import(pathToFileURL(path.join(output, 'api.mjs')));
const { navigationFor } = await import(pathToFileURL(path.join(output, 'navigation.mjs')));
const make = (fetcher, options = {}) => createApi({ token: 'test-token', onUnauthorized() {}, fetcher, ...options });

test('typed adapter preserves mutation body, version and caller idempotency key without retries', async () => {
  let calls = 0;
  const api = make(async (url, init) => {
    calls++;
    assert.equal(url, '/v1/users/user');
    assert.equal(init.headers.Authorization, 'Bearer test-token');
    assert.equal(init.headers['Idempotency-Key'], 'same-key');
    assert.equal(init.method, 'PATCH');
    assert.deepEqual(JSON.parse(init.body), { expected_version: 3, state: 'LOCKED' });
    return Response.json({ version: 4 });
  });
  assert.deepEqual(await api('/v1/users/user', 'PATCH', { expected_version: 3, state: 'LOCKED' }, 'same-key'), { version: 4 });
  assert.equal(calls, 1);
});
test('refund quiescence refusal stays explicit without automatic resubmission', async () => {
  let calls = 0;
  const api = make(async () => {
    calls++;
    return Response.json({ code: 'QUIESCENCE_REQUIRED' }, { status: 409 });
  });
  await assert.rejects(api('/v1/payments/example/refund', 'POST', {}, 'key'), error =>
    error.status === 409 && error.code === 'QUIESCENCE_REQUIRED' && !error.outcomeUnknown &&
    error.message.includes('hạn bằng chứng'));
  assert.equal(calls, 1);
});
test('anonymous login omits bearer and incorrect credentials do not revoke another session', async () => {
  let revoked = 0;
  const api = make(async (_, init) => {
    assert.equal(init.headers.Authorization, undefined);
    return Response.json({ code: 'INVALID_CREDENTIALS' }, { status: 401 });
  }, { token: null, onUnauthorized: () => revoked++ });
  await assert.rejects(api('/v1/auth/login', 'POST', {}), { code: 'INVALID_CREDENTIALS' });
  assert.equal(revoked, 0);
});
test('non-JSON 401 still revokes session; 403 preserves session and reports access denial', async () => {
  let revoked = 0;
  const options = { onUnauthorized: () => revoked++ };
  await assert.rejects(make(async () => new Response('gateway', { status: 401 }), options)('/v1/me'), { status: 401 });
  await assert.rejects(make(async () => new Response('denied', { status: 403 }), options)('/v1/users'), error => error.status === 403 && error.message.includes('quyền'));
  assert.equal(revoked, 1);
});
test('timeout aborts once and marks mutation outcome unknown', async () => {
  let calls = 0;
  const api = make(async (_, init) => {
    calls++;
    return new Promise((_, reject) => init.signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true }));
  }, { timeoutMs: 5 });
  await assert.rejects(api('/v1/auth/logout', 'POST', undefined, 'key'), error => error instanceof ApiError && error.code === 'REQUEST_TIMEOUT' && error.outcomeUnknown && error.message.includes('chưa xác định'));
  assert.equal(calls, 1);
});
test('network, server and malformed success never imply mutation success', async () => {
  for (const fetcher of [async () => { throw new TypeError('offline'); }, async () => new Response('upstream', { status: 503 }), async () => new Response('<html>')]) {
    await assert.rejects(make(fetcher)('/v1/users', 'POST', {}, 'key'), error => error instanceof ApiError && error.outcomeUnknown);
  }
});
test('external paths are rejected before credentials can be sent', async () => {
  const api = make(async () => { assert.fail('must not fetch'); });
  for (const url of ['https://example.com/v1/me', '//example.com/v1/me', '/health']) {
    await assert.rejects(api(url), { code: 'INVALID_PATH' });
  }
});
test('server assessment and dashboard polling headers are retained', async () => {
  const api = make(async () => Response.json({ items: [] }, { headers: {
    'X-Battery-Available': 'false', 'X-Battery-Assessed-At': 'server-time', 'X-BMS-Limits': '80,80,40', 'X-Dashboard-Poll-Seconds': '3',
  } }));
  const data = await api('/v1/batteries/b/telemetry');
  assert.deepEqual(data.assessment, { available: false, at: 'server-time', limits: [80, 80, 40] });
  assert.equal(data.poll_interval_seconds, 3);
});
test('navigation isolates all three roles and fails closed for unknown roles', () => {
  assert.deepEqual(navigationFor('CUSTOMER').map(x => x.id), ['stations', 'reservations', 'recovery']);
  assert.deepEqual(navigationFor('TECHNICIAN').map(x => x.id), ['dashboard', 'alerts', 'stations', 'batteries', 'devices', 'recovery']);
  assert.deepEqual(navigationFor('ADMIN').map(x => x.id), ['dashboard', 'transactions', 'alerts', 'stations', 'reservations', 'batteries', 'devices', 'accounts', 'recovery']);
  assert.deepEqual(navigationFor('UNKNOWN'), []);
});
