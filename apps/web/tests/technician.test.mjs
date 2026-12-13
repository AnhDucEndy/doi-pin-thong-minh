import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';
const root = path.resolve(import.meta.dirname, '..'), out = path.join(root, '.cache', 'technician-test-' + Date.now());
await fs.mkdir(out, { recursive: true });
for (const name of ['api', 'adminModel', 'technicianModel']) {
  const source = await fs.readFile(path.join(root, 'src', name + '.ts'), 'utf8');
  let code = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
  for (const dep of ['api', 'adminModel']) code = code.replaceAll(`'./${dep}'`, `'./${dep}.mjs'`);
  await fs.writeFile(path.join(out, name + '.mjs'), code);
}
const { ApiError } = await import(pathToFileURL(path.join(out, 'api.mjs')));
const { scopedStations, telemetryFreshness, batteryActionBody } = await import(pathToFileURL(path.join(out, 'technicianModel.mjs')));
const now = Date.parse('2026-12-07T12:00:00Z');
const row = { soc: 82, soh: 90, temperature_c: 30, quality_ok: true, received_at: new Date(now - 1000).toISOString() };
const assessment = { available: false, at: new Date(now).toISOString(), limits: [80, 80, 40, 7] };
const evidence = '80000000-0000-4000-8000-000000000001';
test('public station projection is never labelled assigned without a successful scoped detail read', async () => {
  const paths = [];
  const api = async path => { paths.push(path); if (path.startsWith('/v1/stations?')) return { items: [{ station_id: 'allowed' }, { station_id: 'denied' }], next_cursor: null }; if (path.endsWith('/denied')) throw new ApiError('denied', 'STATION_FORBIDDEN', 403); return { id: 'allowed' }; };
  assert.deepEqual((await scopedStations(api)).map(station => station.station_id), ['allowed']);
  assert.ok(!paths.some(path => path.includes('assignments') || path.includes('devices')));
});
test('scope transport failures do not become an empty assignment list', async () => {
  await assert.rejects(scopedStations(async path => { if (path.includes('?')) return { items: [{ station_id: 'id' }], next_cursor: null }; throw new ApiError('offline', 'NETWORK_ERROR', 0); }), { code: 'NETWORK_ERROR' });
});
test('freshness uses server TTL, and freshness never grants availability or restore', () => {
  assert.equal(telemetryFreshness(row, assessment, now), 'fresh'); assert.equal(assessment.available, false);
  assert.equal(telemetryFreshness(row, assessment, now + 7001), 'stale');
  assert.equal(telemetryFreshness(row, { ...assessment, limits: [80, 80, 40, 30] }, now + 7001), 'fresh');
});
test('missing, unknown, future and stale assessment are distinct from fresh telemetry', () => {
  assert.equal(telemetryFreshness(undefined, assessment, now), 'missing');
  assert.equal(telemetryFreshness(row, undefined, now), 'unknown');
  assert.equal(telemetryFreshness({ ...row, received_at: 'invalid' }, assessment, now), 'unknown');
  assert.equal(telemetryFreshness({ ...row, received_at: new Date(now + 1000).toISOString() }, assessment, now), 'unknown');
  assert.equal(telemetryFreshness(row, { ...assessment, at: new Date(now - 10_000).toISOString() }, now), 'stale');
});
test('quality false or incomplete metrics never display verified freshness', () => {
  assert.equal(telemetryFreshness({ ...row, quality_ok: false }, assessment, now), 'unverified');
  assert.equal(telemetryFreshness({ ...row, soc: null }, assessment, now), 'unverified');
});
test('ACTIVATE sends version/reason/evidence only, without custody or stale alert fields', () => {
  assert.deepEqual(batteryActionBody(3, 'ACTIVATE', 'Đã kiểm tra', evidence, 'stale-alert'), { expected_version: 3, action: 'ACTIVATE', reason: 'Đã kiểm tra', evidence_event_id: evidence });
});
test('QUARANTINE has no fabricated evidence or resolve IDs; RESTORE is explicit', () => {
  assert.deepEqual(batteryActionBody(4, 'QUARANTINE', 'Cách ly', '', 'stale'), { expected_version: 4, action: 'QUARANTINE', reason: 'Cách ly' });
  assert.deepEqual(batteryActionBody(5, 'RESTORE', 'Đã kiểm tra', evidence, evidence), { expected_version: 5, action: 'RESTORE', reason: 'Đã kiểm tra', evidence_event_id: evidence, resolve_alert_ids: [evidence] });
});
test('Technician body refuses RETIRE, missing evidence and duplicate/invalid alert IDs', () => {
  for (const args of [[3, 'RETIRE', 'x', evidence, ''], [3, 'RESTORE', 'x', '', ''], [3, 'RESTORE', 'x', evidence, `${evidence},${evidence}`], [3, 'RESTORE', 'x', evidence, 'not-uuid']]) assert.throws(() => batteryActionBody(...args));
});
