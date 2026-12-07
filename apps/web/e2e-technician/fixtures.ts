import { expect, type Page } from '@playwright/test';
export { capture } from '../e2e-admin/fixtures';
export const sid = '10000000-0000-4000-8000-000000000001', otherSid = '10000000-0000-4000-8000-000000000002', slotId = '40000000-0000-4000-8000-000000000001', pinId = '50000000-0000-4000-8000-000000000001', secondPin = '50000000-0000-4000-8000-000000000002', alertId = '70000000-0000-4000-8000-000000000001', evidence = '80000000-0000-4000-8000-000000000001', olderCursor = '90000000-0000-4000-8000-000000000002';
export async function fixture(page: Page) {
  const model = {
    assigned: true, offline: false, extraPin: false, denyTelemetry: false,
    dashboardError: false, empty: false, timeoutBattery: false,
    bmsMode: 'fresh', ttl: 15,
    pin: { id: pinId, serial: 'PIN-KỸ-THUẬT-A', family: 'DEMO_FAMILY_A', lifecycle: 'REGISTERED', location_kind: 'COMPARTMENT', compartment_id: slotId, holder_user_id: null, version: 2 },
    slot: { id: slotId, station_id: sid, slot_no: 1, service_state: 'ACTIVE', door_state: 'CLOSED', observed_present: true, observed_serial: 'PIN-KỸ-THUẬT-A', version: 3 },
    alert: { id: alertId, code: 'BMS_STALE', station_id: sid, compartment_id: slotId, battery_id: pinId, state: 'OPEN', occurrences: 2, version: 4 },
    reads: [] as string[], posts: [] as { path: string; body: any; key: string | undefined }[], unexpected: [] as string[],
  };
  await page.route('**/v1/**', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    const json = (body: unknown, status = 200, headers?: Record<string, string>) => route.fulfill({ json: body, status, headers });
    if (path === '/v1/auth/login') return json({ access_token: 'synthetic-tech-token', token_type: 'Bearer', expires_in: 3600, user: { id: 'tech-fixture', username: 'ky-thuat-demo', role: 'TECHNICIAN', state: 'ACTIVE', version: 1, created_at: '2026-12-07T00:00:00Z' } });
    if (path === '/v1/auth/logout') return json({ accepted: true });
    if (request.method() === 'GET') {
      model.reads.push(path + url.search);
      if (path === '/v1/stations') return json({ items: model.empty ? [] : [sid, otherSid].map((id, index) => ({ station_id: id, name: index ? 'Trạm ngoài phân công' : 'Trạm được giao · Synthetic', address: 'Đại học · API fixture', operational_state: model.offline ? 'OFFLINE' : 'ONLINE', available_count: 0, as_of: new Date().toISOString() })), next_cursor: null });
      if (path === '/v1/stations/' + otherSid || path === '/v1/stations/' + sid && !model.assigned) return json({ code: 'STATION_FORBIDDEN' }, 403);
      if (path === '/v1/stations/' + sid) return json({ id: sid, code: 'TECH-A', name: 'Trạm được giao · Synthetic', address: 'Đại học · API fixture', state: 'ACTIVE', version: 1 });
      if (path === `/v1/stations/${sid}/compartments`) return model.assigned ? json({ items: [model.slot], next_cursor: null }) : json({ code: 'STATION_FORBIDDEN' }, 403);
      if (path === '/v1/dashboard') return model.dashboardError ? json({ code: 'UNAVAILABLE' }, 503) : json({ online_stations: model.empty || !model.assigned || model.offline ? 0 : 1, offline_stations: model.offline ? 1 : 0, open_alerts: model.empty || !model.assigned || model.alert.state === 'RESOLVED' ? 0 : 1, review_swaps: 0, as_of: new Date().toISOString() });
      if (path === '/v1/devices') return json({ items: model.empty || !model.assigned ? [] : [{ id: 'device-fixture', station_id: sid, serial: 'TỦ-KỸ-THUẬT-A', enabled: true, last_received_at: model.offline ? null : new Date().toISOString(), last_seq: 42, version: 1 }], next_cursor: null }, 200, { 'X-Dashboard-Poll-Seconds': '3' });
      if (path === '/v1/batteries') return json({ items: model.empty || !model.assigned ? [] : [model.pin, ...(model.extraPin ? [{ ...model.pin, id: secondPin, serial: 'PIN-KỸ-THUẬT-B' }] : [])], next_cursor: null });
      if ([`/v1/batteries/${pinId}/telemetry`, `/v1/batteries/${secondPin}/telemetry`].includes(path)) {
        if (model.denyTelemetry || !model.assigned) return json({ code: 'STATION_FORBIDDEN' }, 403);
        const history = url.searchParams.get('limit') !== '1', old = url.searchParams.has('cursor');
        const row = (id: string, age: number, soc: number | null) => ({ id, event_id: evidence, battery_id: path.includes(secondPin) ? secondPin : pinId, soc, soh: 90, temperature_c: 30, fault_codes: model.bmsMode === 'quality' ? ['SENSOR_FAULT'] : [], quality_ok: model.bmsMode !== 'quality', measured_at: new Date(Date.now() - age - 100).toISOString(), received_at: new Date(Date.now() - age).toISOString() });
        const rows = model.bmsMode === 'missing' ? [] : old ? [row('old-sample', 60_000, 20)] : [row('latest-sample', model.bmsMode === 'stale' ? 60_000 : 1500, model.bmsMode === 'fields' ? null : 82), ...(history ? [row(olderCursor, 2500, 81)] : [])];
        return json({ items: rows, next_cursor: history && !old && rows.length ? olderCursor : null }, 200, model.bmsMode === 'unknown' ? undefined : { 'X-Battery-Available': 'false', 'X-Battery-Assessed-At': new Date().toISOString(), 'X-BMS-Limits': `80,80,40,${model.ttl}` });
      }
      if (path === '/v1/alerts') return json({ items: model.empty || !model.assigned ? [] : [model.alert], next_cursor: null });
    } else if (request.method() === 'POST') {
      const body = request.postDataJSON(); model.posts.push({ path, body, key: request.headers()['idempotency-key'] });
      if (path === `/v1/batteries/${pinId}/actions`) { if (model.timeoutBattery) return; model.pin.lifecycle = body.action === 'QUARANTINE' ? 'QUARANTINED' : 'IN_SERVICE'; model.pin.version++; if (body.action === 'RESTORE' && body.resolve_alert_ids?.includes(alertId)) { model.alert.state = 'RESOLVED'; model.alert.version++; } return json(model.pin); }
      if (path === `/v1/compartments/${slotId}/actions`) { model.slot.service_state = body.action === 'SET_MAINTENANCE' ? 'MAINTENANCE' : 'ACTIVE'; model.slot.version++; return json(model.slot); }
      if (path === `/v1/alerts/${alertId}/acknowledge`) { model.alert.state = 'ACKNOWLEDGED'; model.alert.version++; return json(model.alert); }
      if (path === `/v1/alerts/${alertId}/resolve`) { model.alert.state = 'RESOLVED'; model.alert.version++; return json(model.alert); }
    }
    model.unexpected.push(request.method() + ' ' + path); return json({ code: 'FORBIDDEN' }, 403); // No proxy fallback.
  });
  return model;
}
export async function login(page: Page) {
  await page.goto('/'); await page.getByLabel('Tên tài khoản').fill('ky-thuat-demo'); await page.getByLabel('Mật khẩu', { exact: true }).fill('synthetic-fixture-password'); await page.getByRole('button', { name: 'Đăng nhập →' }).click();
  await expect(page.getByRole('heading', { name: 'Tổng quan kỹ thuật', exact: true })).toBeVisible();
}
export async function nav(page: Page, name: string) { await page.getByRole('navigation').getByRole('button', { name, exact: true }).click(); }
export async function battery(page: Page) { await nav(page, 'Pin và BMS'); await page.getByRole('button', { name: 'Kiểm tra BMS PIN-KỸ-THUẬT-A', exact: true }).click(); await expect(page.getByRole('region', { name: 'Chi tiết pin kỹ thuật' })).toBeVisible(); }
