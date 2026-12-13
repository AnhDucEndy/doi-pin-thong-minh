import { expect, type Page, type TestInfo } from '@playwright/test';

export const stationId = '10000000-0000-4000-8000-000000000001';
export const swapId = '20000000-0000-4000-8000-000000000001';
export function swap(state = 'VERIFIED', id = swapId) {
  return { id, customer_id: 'fixture-customer', station_id: stationId, state, version: 1, verified_via: 'QR', policy_id: 'fixture-policy',
    amount_minor: state === 'VERIFIED' ? null : 9000, currency: 'VND', created_at: '2026-12-07T01:00:00Z',
    consented_at: null as string | null, reservation_expires_at: new Date(Date.now() + 120_000).toISOString(),
    return_observed_at: null as string | null, pickup_observed_at: null as string | null, review_reason: null as string | null, closed_at: null as string | null,
    old_battery_id: 'fixture-old', new_battery_id: 'fixture-new', return_compartment_id: 'fixture-return-slot', supply_compartment_id: 'fixture-supply-slot' };
}
export async function fixture(page: Page) {
  const model = {
    stations: [
      { station_id: stationId, name: 'Trạm Đại học · API fixture', address: 'Khu A, cổng trường · Dữ liệu tổng hợp', operational_state: 'ONLINE', available_count: 4, as_of: new Date().toISOString() },
      { station_id: '10000000-0000-4000-8000-000000000002', name: 'Trạm Khu B · API fixture', address: 'Khu B · Dữ liệu tổng hợp', operational_state: 'OFFLINE', available_count: 0, as_of: new Date().toISOString() },
    ],
    current: null as ReturnType<typeof swap> | null,
    history: [] as ReturnType<typeof swap>[], nextCursor: null as string | null,
    historyNext: [] as ReturnType<typeof swap>[], historyQueries: [] as string[],
    payment: { id: '30000000-0000-4000-8000-000000000001', state: 'PENDING', version: 1, amount_minor: 9000, currency: 'VND', provider_reference: null as string | null },
    posts: [] as { path: string; body: any; key: string | undefined }[], unexpected: [] as string[],
    timeoutConsent: false, timeoutReserve: false, qrTtl: 120, denyDetail: false,
  };
  await page.route('**/v1/**', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body });
    if (request.method() === 'POST') {
      if (path === '/v1/auth/login') return json({ access_token: 'synthetic-token-customer', token_type: 'Bearer', expires_in: 3600,
        user: { id: 'fixture-customer', username: 'khach-demo', role: 'CUSTOMER', state: 'ACTIVE', version: 1, created_at: '2026-12-07T00:00:00Z' } });
      model.posts.push({ path, body: request.postDataJSON(), key: request.headers()['idempotency-key'] });
      if (path === '/v1/qr-challenges') return json({ challenge_id: 'fixture-challenge', station_id: stationId, qr_token: 'SYNTHETIC-ONE-TIME-QR-NOT-A-CREDENTIAL', expires_at: new Date(Date.now() + model.qrTtl * 1000).toISOString() }, 201);
      if (path === `/v1/swaps/${swapId}/reserve` && model.current) {
        if (model.timeoutReserve) return;
        model.current = { ...model.current, state: 'RESERVED', version: model.current.version + 1, amount_minor: 9000 }; return json(model.current);
      }
      if (path === `/v1/swaps/${swapId}/cancel` && model.current) {
        model.current = { ...model.current, state: 'CANCELLED', version: model.current.version + 1, closed_at: new Date().toISOString() }; return json(model.current);
      }
      if (path === `/v1/swaps/${swapId}/consent` && model.current) {
        if (model.timeoutConsent) return; // Actual browser AbortController will time out; no synthetic success.
        model.current = { ...model.current, state: 'AWAITING_PAYMENT', version: model.current.version + 1, consented_at: new Date().toISOString() }; return json(model.current, 202);
      }
    } else if (request.method() === 'GET') {
      if (path === '/v1/stations') return json({ items: model.stations, next_cursor: null });
      if (path === '/v1/swaps') {
        if (url.searchParams.get('active') === 'true') return json({ items: model.current && !['COMPLETED', 'CANCELLED', 'CLOSED_COMPENSATED'].includes(model.current.state) ? [model.current] : [], next_cursor: null });
        model.historyQueries.push(url.search);
        return json({ items: url.searchParams.has('cursor') ? model.historyNext : model.history, next_cursor: url.searchParams.has('cursor') ? null : model.nextCursor });
      }
      if (path.endsWith('/payment')) return json(model.payment);
      if (/^\/v1\/payments\/[^/]+\/refund$/.test(path)) return json({ code: 'RESOURCE_NOT_FOUND' }, 404);
      const found = [model.current, ...model.history, ...model.historyNext].find(item => item && path === '/v1/swaps/' + item.id);
      if (found) return model.denyDetail ? json({ code: 'FORBIDDEN' }, 403) : json(found);
    }
    model.unexpected.push(request.method() + ' ' + path);
    return json({ code: 'FORBIDDEN' }, 403); // Never forward to Vite's Backend proxy.
  });
  return model;
}
export async function login(page: Page) {
  await page.goto('/'); await page.getByLabel('Tên tài khoản').fill('khach-demo');
  await page.getByLabel('Mật khẩu', { exact: true }).fill('synthetic-fixture-password');
  await page.getByRole('button', { name: 'Đăng nhập →' }).click();
  await expect(page.getByRole('heading', { name: 'Chọn trạm đổi pin' })).toBeVisible();
}
export async function sessions(page: Page) {
  await page.getByRole('button', { name: 'QR/RFID và giữ tài nguyên', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Phiên đổi pin của bạn' })).toBeVisible();
}
export async function capture(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => {
    if (document.getElementById('fixture-banner')) return;
    const banner = document.createElement('div'); banner.id = 'fixture-banner';
    banner.textContent = 'DỮ LIỆU API FIXTURE TỔNG HỢP · KHÔNG KẾT NỐI BACKEND';
    banner.style.cssText = 'background:#f2e2ad;color:#503a0a;padding:12px 20px;text-align:center;font:600 12px system-ui;';
    document.body.prepend(banner);
  });
  await page.screenshot({ path: info.outputPath(name + '.png'), fullPage: true });
}
