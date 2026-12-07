import { expect, type Page, type TestInfo } from '@playwright/test';
export const sid = '10000000-0000-4000-8000-000000000001', uid = '20000000-0000-4000-8000-000000000001', did = '30000000-0000-4000-8000-000000000001', slotid = '40000000-0000-4000-8000-000000000001', bid = '50000000-0000-4000-8000-000000000001', swapid = '60000000-0000-4000-8000-000000000001', pid = '70000000-0000-4000-8000-000000000001';
export async function fixture(page: Page) {
  const model = {
    users: [{ id: 'admin-fixture', username: 'admin-demo', role: 'ADMIN', state: 'ACTIVE', version: 1, created_at: '2026-12-07T00:00:00Z' }, { id: uid, username: 'tech-demo', role: 'TECHNICIAN', state: 'ACTIVE', version: 3, created_at: '2026-12-07T00:00:00Z' }, { id: 'customer-fixture', username: 'khach-demo', role: 'CUSTOMER', state: 'ACTIVE', version: 1, created_at: '2026-12-07T00:00:00Z' }],
    station: { id: sid, code: 'DEMO-A', name: 'Trạm Đại học · Synthetic', address: 'Khu A · API fixture', state: 'ACTIVE', version: 2 },
    slots: [{ id: slotid, station_id: sid, slot_no: 1, service_state: 'ACTIVE', door_state: 'CLOSED', observed_present: false, observed_serial: null, version: 4 }],
    devices: [{ id: did, station_id: sid, serial: 'TỦ-DEMO-01', enabled: true, version: 5, last_received_at: '2026-12-07T01:00:00Z', last_seq: 42 }],
    batteries: [{ id: bid, serial: 'PIN-DEMO-01', family: 'DEMO_FAMILY_A', lifecycle: 'REGISTERED', location_kind: 'UNKNOWN', compartment_id: null, holder_user_id: null, version: 2 }],
    dashboard: { online_stations: 1, offline_stations: 0, open_alerts: 2, review_swaps: 1, as_of: '2026-12-07T01:00:00Z' },
    alerts: [{ id: 'alert-fixture', code: 'COMMAND_TIMEOUT', state: 'ACKNOWLEDGED', station_id: sid, compartment_id: slotid, battery_id: null, occurrences: 2, version: 2 }],
    swap: { id: swapid, station_id: sid, customer_id: 'customer-fixture', state: 'REVIEW_REQUIRED', version: 4, verified_via: 'QR', created_at: '2026-12-07T01:00:00Z', amount_minor: 9000, currency: 'VND', consented_at: '2026-12-07T01:01:00Z', reservation_expires_at: null, return_observed_at: null, pickup_observed_at: null, review_reason: 'COMMAND_TIMEOUT', closed_at: null },
    payment: { id: pid, state: 'UNKNOWN', version: 3, amount_minor: 9000, currency: 'VND', provider_reference: null as string | null },
    mutations: [] as { path: string; method: string; body: any; key: string | undefined }[], reads: [] as string[], unexpected: [] as string[],
    dashboardError: false, denyUsers: false, timeoutAssignment: false,
  };
  model.users.push({ ...model.users[0], id: 'admin-backup-fixture', username: 'admin-du-phong' }); // Self-change fixture retains another active Admin.
  await page.route('**/v1/**', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname, method = request.method();
    const json = (body: unknown, status = 200) => route.fulfill({ json: body, status });
    if (path === '/v1/auth/login') return json({ access_token: 'synthetic-admin-token', token_type: 'Bearer', expires_in: 3600, user: model.users[0] });
    if (path === '/v1/auth/logout') return json({ accepted: true });
    if (method === 'GET') {
      model.reads.push(path + url.search);
      if (path === '/v1/dashboard') return model.dashboardError ? json({ code: 'UNAVAILABLE' }, 503) : json(model.dashboard);
      if (path === '/v1/users') return model.denyUsers ? json({ code: 'FORBIDDEN' }, 403) : json({ items: model.users, next_cursor: null });
      if (path === '/v1/stations') return json({ items: [{ station_id: sid, name: model.station.name, address: model.station.address, operational_state: model.station.state === 'ACTIVE' ? 'ONLINE' : model.station.state, available_count: 3, as_of: '2026-12-07T01:00:00Z' }], next_cursor: null });
      if (path === '/v1/stations/' + sid) return json(model.station);
      if (path === `/v1/stations/${sid}/compartments`) return json({ items: model.slots, next_cursor: null });
      if (path === '/v1/devices') return json({ items: model.devices, next_cursor: null });
      if (path === '/v1/batteries') return json({ items: model.batteries, next_cursor: null });
      if (path === `/v1/batteries/${bid}/telemetry`) return json({ items: [{ id: 'reading-fixture', soc: 82, soh: 91, temperature_c: 30, fault_codes: [], quality_ok: true, received_at: '2026-12-07T01:00:00Z' }], next_cursor: null });
      if (path === '/v1/alerts') return json({ items: model.alerts, next_cursor: null });
      if (path === '/v1/swaps') return json({ items: [model.swap], next_cursor: null });
      if (path === '/v1/swaps/' + swapid) return json(model.swap);
      if (path === `/v1/swaps/${swapid}/payment`) return json(model.payment);
    } else {
      const body = request.postDataJSON(); model.mutations.push({ path, method, body, key: request.headers()['idempotency-key'] });
      if (path === '/v1/users' && method === 'POST') { const created = { ...model.users[2], id: 'new-fixture', username: body.username, role: body.role }; model.users.push(created); return json(created, 201); }
      if (path === '/v1/users/' + uid && method === 'PATCH') { Object.assign(model.users[1], body, { version: model.users[1].version + 1 }); return json(model.users[1]); }
      if (path === '/v1/users/admin-fixture' && method === 'PATCH') { Object.assign(model.users[0], body, { version: model.users[0].version + 1 }); return json(model.users[0]); }
      if (path === '/v1/users/customer-fixture/credentials' && method === 'POST') return json({ id: 'credential-fixture', user_id: 'customer-fixture', revoked: false }, 201);
      if (path === '/v1/credentials/credential-fixture/revoke' && method === 'POST') return json({ id: 'credential-fixture', user_id: 'customer-fixture', revoked: true });
      if (path === `/v1/users/${uid}/station-assignments` && method === 'PUT') { if (model.timeoutAssignment) return; model.users[1].version++; return json(model.users[1]); }
      if (path === '/v1/stations' && method === 'POST') return json({ ...model.station, ...body }, 201);
      if (path === '/v1/stations/' + sid && method === 'PATCH') { Object.assign(model.station, body, { version: model.station.version + 1 }); return json(model.station); }
      if (path === `/v1/stations/${sid}/compartments`) { model.slots.push({ ...model.slots[0], id: '40000000-0000-4000-8000-000000000002', slot_no: body.slot_no, service_state: 'BLOCKED', door_state: 'UNKNOWN', version: 1 }); return json(model.slots[1], 201); }
      if (path === `/v1/compartments/${slotid}/actions`) { model.slots[0].service_state = body.action === 'RETIRE' ? 'RETIRED' : 'MAINTENANCE'; model.slots[0].version++; return json(model.slots[0]); }
      if (path === '/v1/devices/' + did && method === 'PATCH') { Object.assign(model.devices[0], body, { version: model.devices[0].version + 1 }); return json(model.devices[0]); }
      if (path === '/v1/batteries') return json({ ...model.batteries[0], ...body }, 201);
      if (path === `/v1/batteries/${bid}/actions`) { model.batteries[0].lifecycle = 'RETIRED'; model.batteries[0].version++; return json(model.batteries[0]); }
      if (path === `/v1/payments/${pid}/reconcile`) { model.payment.state = 'SUCCEEDED'; model.payment.version++; model.payment.provider_reference = 'SYNTHETIC-CHARGE-RECEIPT'; return json(model.payment, 202); }
    }
    model.unexpected.push(method + ' ' + path); return json({ code: 'FORBIDDEN' }, 403); // Never forward API.
  });
  return model;
}
export async function login(page: Page) {
  await page.goto('/'); await page.getByLabel('Tên tài khoản').fill('admin-demo'); await page.getByLabel('Mật khẩu', { exact: true }).fill('synthetic-password-only');
  await page.getByRole('button', { name: 'Đăng nhập →' }).click(); await expect(page.getByRole('heading', { name: 'Tổng quan vận hành', exact: true })).toBeVisible();
}
export async function nav(page: Page, label: string) { await page.getByRole('navigation').getByRole('button', { name: label, exact: true }).click(); }
export async function capture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.evaluate(() => { if (document.getElementById('fixture-banner')) return; const banner = document.createElement('div'); banner.id = 'fixture-banner'; banner.textContent = 'DỮ LIỆU API FIXTURE TỔNG HỢP · KHÔNG KẾT NỐI BACKEND'; banner.style.cssText = 'background:#f2e2ad;color:#503a0a;padding:12px;text-align:center;font:600 12px system-ui'; document.body.prepend(banner); });
  await page.screenshot({ path: info.outputPath(name + '.png'), fullPage: true });
}
