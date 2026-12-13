import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';
const root = path.resolve(import.meta.dirname, '..'), out = path.join(root, '.cache', 'admin-test-' + Date.now());
await fs.mkdir(out, { recursive: true });
for (const name of ['api', 'CustomerUI', 'AdminUI', 'adminModel']) {
  const source = await fs.readFile(path.join(root, 'src', name + (name.endsWith('UI') ? '.tsx' : '.ts')), 'utf8');
  let code = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  for (const dep of ['api', 'CustomerUI']) code = code.replaceAll(`'./${dep}'`, `'./${dep}.mjs'`);
  await fs.writeFile(path.join(out, name + '.mjs'), code);
}
const { ApiError } = await import(pathToFileURL(path.join(out, 'api.mjs')));
const { AdminMutations, adminMutations } = await import(pathToFileURL(path.join(out, 'AdminUI.mjs')));
const { assignmentBody, initialBatteryBody, allPages } = await import(pathToFileURL(path.join(out, 'adminModel.mjs')));
test('assignment DTO is exact full replacement including explicit empty replacement, no version', () => {
  assert.deepEqual(assignmentBody(['a', 'b']), { station_ids: ['a', 'b'] });
  assert.deepEqual(assignmentBody([]), { station_ids: [] });
  assert.throws(() => assignmentBody(['a', 'a']));
});
test('pending assignment PUT prevents duplicate requests and retains no body or credentials', async () => {
  let finish; let calls = 0;
  const journal = new AdminMutations(async (path, method, body, key) => {
    calls++; assert.equal(path, '/v1/users/tech/station-assignments'); assert.equal(method, 'PUT');
    assert.deepEqual(body, { station_ids: ['station'] }); assert.match(key, /^[0-9a-f-]{36}$/);
    return new Promise(resolve => { finish = resolve; });
  });
  const result = journal.run('user:tech', '/v1/users/tech/station-assignments', 'PUT', assignmentBody(['station']));
  await assert.rejects(journal.run('user:tech', '/v1/users/tech/station-assignments', 'PUT', assignmentBody([])), { code: 'OUTCOME_UNCONFIRMED' });
  assert.deepEqual(Object.keys(journal.attempts.get('user:tech')).sort(), ['key', 'uncertain']);
  finish({ version: 2 }); await result; assert.equal(calls, 1);
});
for (const failure of [new ApiError('timeout', 'REQUEST_TIMEOUT', 0, true), new ApiError('unknown', 'HTTP_503', 503, true), new Error('network lost')]) {
  test('uncertain ' + failure.message + ' blocks same entity across navigation without mutation retry', async () => {
    let calls = 0; const api = async () => { calls++; throw failure; };
    const journal = adminMutations(api);
    await assert.rejects(journal.run('device:one', '/v1/devices/one', 'PATCH', { expected_version: 3, enabled: false }));
    await assert.rejects(adminMutations(api).run('device:one', '/v1/devices/one', 'PATCH', { expected_version: 4, enabled: true }));
    assert.equal(calls, 1); assert.equal(journal.attempts.get('device:one').uncertain, true);
  });
}
test('known conflict permits a new explicit decision with a new version and key, no auto retry', async () => {
  let count = 0; const keys = [];
  const journal = new AdminMutations(async (_, method, body, key) => {
    assert.equal(method, 'PATCH'); count++; keys.push(key);
    if (count === 1) throw new ApiError('version', 'VERSION_CONFLICT', 409);
    assert.equal(body.expected_version, 4); return { version: 5 };
  });
  await assert.rejects(journal.run('user:one', '/v1/users/one', 'PATCH', { expected_version: 3, state: 'LOCKED' }));
  assert.equal(count, 1); await journal.run('user:one', '/v1/users/one', 'PATCH', { expected_version: 4, state: 'LOCKED' });
  assert.notEqual(keys[0], keys[1]);
});
test('new session has a separate mutation journal', () => {
  assert.notEqual(adminMutations(async () => ({})), adminMutations(async () => ({})));
});
test('battery initial placement emits only the selected location fields', () => {
  const form = new FormData(); form.set('serial', 'PIN'); form.set('family', 'DEMO_FAMILY_A'); form.set('location_kind', 'UNKNOWN'); form.set('holder_user_id', 'stale-user');
  assert.deepEqual(initialBatteryBody(form), { serial: 'PIN', family: 'DEMO_FAMILY_A', location_kind: 'UNKNOWN' });
});
test('all-pages reader follows only actual cursor/limit contract', async () => {
  const paths = []; const api = async path => { paths.push(path); return paths.length === 1 ? { items: ['one'], next_cursor: 'cursor' } : { items: ['two'], next_cursor: null }; };
  assert.deepEqual(await allPages(api, '/v1/users'), ['one', 'two']);
  assert.deepEqual(paths, ['/v1/users?limit=100', '/v1/users?limit=100&cursor=cursor']);
});
