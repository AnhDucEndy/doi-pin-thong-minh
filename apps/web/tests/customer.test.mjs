import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const root = path.resolve(import.meta.dirname, '..');
const output = path.join(root, '.cache', 'customer-test-' + Date.now());
await fs.mkdir(output, { recursive: true });
for (const name of ['api', 'customerModel', 'customerMutations', 'SwapProgress']) {
  const source = await fs.readFile(path.join(root, 'src', name + (name === 'SwapProgress' ? '.tsx' : '.ts')), 'utf8');
  let code = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  for (const dependency of ['api', 'customerModel']) code = code.replaceAll(`'./${dependency}'`, `'./${dependency}.mjs'`);
  await fs.writeFile(path.join(output, name + '.mjs'), code);
}
const { ApiError } = await import(pathToFileURL(path.join(output, 'api.mjs')));
const { CustomerMutations, customerMutations } = await import(pathToFileURL(path.join(output, 'customerMutations.mjs')));
const { remaining, swapsPath, money } = await import(pathToFileURL(path.join(output, 'customerModel.mjs')));
const { SwapProgress } = await import(pathToFileURL(path.join(output, 'SwapProgress.mjs')));

test('cursor filters match runtime parameters and do not invent date/text filters', () => {
  assert.equal(swapsPath(true, null), '/v1/swaps?active=true&limit=10');
  assert.equal(swapsPath(false, 'cursor-id'), '/v1/swaps?active=false&limit=10&cursor=cursor-id');
});
test('expiry is display-only and a missing quote is never replaced with a fee default', () => {
  const swap = { state: 'RESERVED', reservation_expires_at: '2026-12-07T00:00:00Z' };
  assert.equal(remaining(swap.reservation_expires_at, Date.parse('2026-12-07T01:00:00Z')), 0);
  assert.equal(swap.state, 'RESERVED');
  assert.equal(remaining('invalid-date'), null);
  assert.equal(money(null), 'Chưa có báo giá');
  assert.match(money(9000), /9\.000 VND/);
});
test('duplicate clicks perform one POST with unchanged version/body and an idempotency key', async () => {
  let resolve, calls = 0;
  const api = async (url, method, body, key) => {
    calls++; assert.equal(url, '/v1/swaps/id/reserve'); assert.equal(method, 'POST');
    assert.deepEqual(body, { expected_version: 7 }); assert.match(key, /^[0-9a-f-]{36}$/);
    return new Promise(done => { resolve = done; });
  };
  const journal = new CustomerMutations(api);
  const first = journal.run('reserve:id', '/v1/swaps/id/reserve', { expected_version: 7 });
  await assert.rejects(journal.run('reserve:id', '/v1/swaps/id/reserve', { expected_version: 7 }), { code: 'OUTCOME_UNCONFIRMED' });
  resolve({ state: 'RESERVED' }); await first; assert.equal(calls, 1);
});
for (const code of ['REQUEST_TIMEOUT', 'NETWORK_ERROR', 'HTTP_503']) {
  test(code + ' remains uncertain across navigation; no retry or new key', async () => {
    let calls = 0;
    const api = async () => { calls++; throw new ApiError('unknown', code, code === 'HTTP_503' ? 503 : 0, true); };
    const journal = customerMutations(api);
    await assert.rejects(journal.run('consent:id', '/v1/swaps/id/consent', { accept: true }));
    assert.equal(journal.attempts.get('consent:id').state, 'uncertain');
    await assert.rejects(customerMutations(api).run('consent:id', '/v1/swaps/id/consent', { accept: true }));
    assert.equal(calls, 1);
    assert.notEqual(customerMutations(async () => ({})), journal);
  });
}
test('known 409 permits a new explicit decision with refreshed version, never automatically retries', async () => {
  const keys = []; let calls = 0;
  const journal = new CustomerMutations(async (_, __, body, key) => {
    keys.push(key); calls++;
    if (calls === 1) throw new ApiError('version conflict', 'VERSION_CONFLICT', 409);
    assert.equal(body.expected_version, 8); return { state: 'RESERVED' };
  });
  await assert.rejects(journal.run('reserve:id', '/v1/swaps/id/reserve', { expected_version: 7 }));
  assert.equal(calls, 1);
  await journal.run('reserve:id', '/v1/swaps/id/reserve', { expected_version: 8 });
  assert.notEqual(keys[0], keys[1]);
});
test('waiting, review, timeout and unknown progress never imply delivery', () => {
  for (const state of ['AWAITING_PAYMENT', 'AWAITING_RETURN', 'RETURN_ACCEPTED', 'AWAITING_PICKUP', 'REVIEW_REQUIRED', 'UNKNOWN']) {
    const html = renderToStaticMarkup(React.createElement(SwapProgress, { swap: { state, review_reason: state === 'REVIEW_REQUIRED' ? 'COMMAND_TIMEOUT' : null } }));
    assert.match(html, /Chưa có thời điểm xác minh nhận pin/);
    assert.doesNotMatch(html, /Đổi pin mô phỏng đã hoàn tất:/);
    if (state === 'UNKNOWN') assert.match(html, /chưa thể kết luận hoàn tất/);
    if (state === 'REVIEW_REQUIRED') assert.match(html, /Hết thời gian chờ/);
  }
});
test('handover timestamps and completion use only server fields', () => {
  const html = renderToStaticMarkup(React.createElement(SwapProgress, { swap: {
    state: 'COMPLETED', return_observed_at: '2026-12-07T00:00:00Z', pickup_observed_at: '2026-12-07T00:01:00Z',
  } }));
  assert.match(html, /Đổi pin mô phỏng đã hoàn tất:/); assert.match(html, /Đã xác minh nhận pin:/);
});
