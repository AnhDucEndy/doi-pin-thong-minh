import { test, expect } from '@playwright/test';
import { battery, capture, evidence, fixture, login, nav, sid, pinId, secondPin, slotId, alertId, olderCursor } from './fixtures';
test('assigned scope/dashboard/navigation and desktop/tablet layout', async ({ page }, info) => {
  const model = await fixture(page); await page.setViewportSize({ width: 1440, height: 1000 }); await login(page);
  await expect(page.getByRole('heading', { name: 'Trạm được giao · Synthetic', exact: true })).toBeVisible(); await expect(page.getByText('Trạm ngoài phân công', { exact: true })).toHaveCount(0);
  for (const name of ['Tài khoản', 'Giao dịch và khoản thu', 'QR/RFID và giữ tài nguyên']) await expect(page.getByRole('navigation').getByRole('button', { name, exact: true })).toHaveCount(0);
  await capture(page, info, 'technician-dashboard-desktop-synthetic'); await page.setViewportSize({ width: 820, height: 1180 }); expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); await capture(page, info, 'technician-dashboard-tablet-synthetic');
  expect(model.reads.some(path => /swaps|users|assignments|device\/commands/.test(path))).toBe(false); expect(model.unexpected).toEqual([]);
});
test('dashboard error recovery and empty scope do not fabricate assignments', async ({ page }) => {
  const model = await fixture(page); model.empty = true; model.dashboardError = true; await login(page); await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.getByText('Chưa có trạm được phép truy cập trong lần kiểm tra này.')).toBeVisible(); model.dashboardError = false; await page.getByRole('button', { name: 'Thử tải lại', exact: true }).click(); await expect(page.getByRole('alert')).toHaveCount(0);
  expect(model.unexpected).toEqual([]);
});
test('BMS latest vs history pagination, server assessment and evidence form', async ({ page }, info) => {
  const model = await fixture(page); await login(page); await battery(page);
  await expect(page.getByText('Mẫu và đánh giá còn mới theo TTL server', { exact: true })).toBeVisible(); await expect(page.getByText('Backend đánh giá khả dụng: Không', { exact: false })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Biểu đồ mẫu BMS trên trang lịch sử' })).toBeVisible();
  await page.getByRole('button', { name: 'Mẫu cũ hơn', exact: true }).click();
  await expect(page.getByText('Trang 2 · tối đa20 mẫu', { exact: true })).toBeVisible(); await expect(page.getByText('Mẫu và đánh giá còn mới theo TTL server', { exact: true })).toBeVisible();
  expect(model.reads).toContain(`/v1/batteries/${pinId}/telemetry?limit=20&cursor=${olderCursor}`);
  await page.getByRole('button', { name: 'Mẫu mới hơn', exact: true }).click(); await expect(page.getByRole('img', { name: 'Biểu đồ mẫu BMS trên trang lịch sử' })).toBeVisible();
  await capture(page, info, 'bms-evidence-desktop-synthetic');
  await page.setViewportSize({ width: 820, height: 1180 }); expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); await capture(page, info, 'bms-evidence-tablet-synthetic');
  expect(model.unexpected).toEqual([]);
});
for (const [mode, label] of [['stale', 'Dữ liệu hoặc đánh giá đã cũ'], ['unknown', 'Chưa xác định độ mới'], ['missing', 'Thiếu dữ liệu BMS'], ['quality', 'Mẫu thiếu trường hoặc chưa xác minh chất lượng'], ['fields', 'Mẫu thiếu trường hoặc chưa xác minh chất lượng']]) {
  test('BMS state ' + mode + ' does not infer availability/restoration', async ({ page }) => {
    const model = await fixture(page); model.bmsMode = mode; await login(page); await battery(page);
    await expect(page.getByText(label, { exact: true })).toBeVisible(); await expect(page.getByText('Backend đánh giá khả dụng: Có', { exact: false })).toHaveCount(0); expect(model.posts).toHaveLength(0); expect(model.unexpected).toEqual([]);
    if (mode === 'fields') {
      await expect(page.getByText('Cần ít nhất hai mẫu', { exact: false })).toBeVisible();
      await page.getByLabel('Đại lượng biểu đồ').selectOption('soh'); await expect(page.getByRole('img', { name: 'Biểu đồ mẫu BMS trên trang lịch sử' })).toBeVisible();
      await page.getByLabel('Đại lượng biểu đồ').selectOption('temperature_c'); await expect(page.locator('.bms-plot .chart-unit')).toHaveText('°C');
    }
  });
}
test('ACTIVATE then QUARANTINE/RESTORE preserve evidence/version/key and explicit pin alert IDs', async ({ page }) => {
  const model = await fixture(page); model.alert.state = 'RESOLVED'; await login(page); await battery(page); page.on('dialog', dialog => dialog.accept());
  await page.getByLabel('Lý do kiểm tra pin').fill('Xác minh đưa vào phục vụ'); await page.getByLabel('ID SNAPSHOT pin', { exact: true }).fill(evidence); await page.getByRole('button', { name: 'Gửi yêu cầu xử lý pin' }).click();
  await expect(page.getByLabel('Thao tác pin')).toHaveValue('QUARANTINE');
  model.alert.state = 'OPEN';
  await page.getByLabel('Lý do kiểm tra pin').fill('Cách ly để kiểm tra'); await page.getByRole('button', { name: 'Gửi yêu cầu xử lý pin' }).click(); await expect(page.getByLabel('Thao tác pin')).toHaveValue('RESTORE');
  await page.getByLabel('Lý do kiểm tra pin').fill('Đủ bằng chứng phục hồi'); await page.getByLabel('ID SNAPSHOT pin', { exact: true }).fill(evidence); await page.getByLabel('ID cảnh báo pin cần resolve cùng RESTORE').fill(alertId); await page.getByRole('button', { name: 'Gửi yêu cầu xử lý pin' }).click(); await expect(page.getByLabel('Thao tác pin')).toHaveValue('QUARANTINE');
  expect(model.posts.map(item => item.body)).toEqual([{ expected_version: 2, action: 'ACTIVATE', reason: 'Xác minh đưa vào phục vụ', evidence_event_id: evidence }, { expected_version: 3, action: 'QUARANTINE', reason: 'Cách ly để kiểm tra' }, { expected_version: 4, action: 'RESTORE', reason: 'Đủ bằng chứng phục hồi', evidence_event_id: evidence, resolve_alert_ids: [alertId] }]);
  for (const post of model.posts) expect(post.key).toMatch(/^[0-9a-f-]{36}$/); expect(model.unexpected).toEqual([]);
});
test('compartment maintenance and evidence restore use exact DTOs; revoke clears detail', async ({ page }, info) => {
  const model = await fixture(page); model.alert.state = 'RESOLVED'; model.pin.lifecycle = 'IN_SERVICE'; await login(page); await nav(page, 'Trạm và ngăn tủ'); await page.getByRole('button', { name: 'Kiểm tra trạm Trạm được giao', exact: false }).click(); page.on('dialog', dialog => dialog.accept());
  await page.getByLabel('Lý do ngăn 1').fill('Bảo trì kiểm tra'); await page.getByRole('button', { name: 'Bảo trì ngăn 1', exact: true }).click(); await expect(page.getByLabel('Thao tác ngăn 1')).toHaveValue('RESTORE');
  await page.getByLabel('Lý do ngăn 1').fill('Kiểm tra đúng ngăn'); await page.getByLabel('ID SNAPSHOT ngăn 1').fill(evidence); await capture(page, info, 'maintenance-evidence-synthetic');
  await page.getByRole('button', { name: 'Gửi bằng chứng khôi phục ngăn 1' }).click(); await expect(page.getByLabel('Thao tác ngăn 1')).toHaveValue('SET_MAINTENANCE');
  expect(model.posts.map(item => item.body)).toEqual([{ expected_version: 3, action: 'SET_MAINTENANCE', reason: 'Bảo trì kiểm tra' }, { expected_version: 4, action: 'RESTORE', reason: 'Kiểm tra đúng ngăn', evidence_event_id: evidence }]);
  model.assigned = false; await page.getByRole('region', { name: 'Chi tiết trạm kỹ thuật' }).getByRole('button', { name: 'Tải lại', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Chi tiết trạm kỹ thuật' }).getByRole('alert')).toBeVisible(); await expect(page.getByLabel('Lý do ngăn 1')).toHaveCount(0); expect(model.unexpected).toEqual([]);
});
test('IoT offline/heartbeat and BMS staleness remain independent', async ({ page }) => {
  const model = await fixture(page); model.offline = true; model.bmsMode = 'stale'; await login(page); await nav(page, 'Thiết bị và IoT');
  await expect(page.getByText('TỦ-KỸ-THUẬT-A', { exact: true })).toBeVisible(); await expect(page.getByText('Mất kết nối', { exact: true })).toBeVisible(); await expect(page.getByText('Chưa có heartbeat hợp lệ', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: /Vô hiệu hóa|Đăng ký thiết bị|Mở cửa/ })).toHaveCount(0); await battery(page); await expect(page.getByText('Dữ liệu hoặc đánh giá đã cũ', { exact: true })).toBeVisible(); expect(model.unexpected).toEqual([]);
});
test('ACK and resolve are separate; resolve does not restore pin or compartment', async ({ page }, info) => {
  const model = await fixture(page); model.pin.lifecycle = 'QUARANTINED'; model.slot.service_state = 'BLOCKED'; await login(page); await nav(page, 'Cảnh báo'); await page.getByRole('button', { name: 'Kiểm tra cảnh báo BMS_STALE' }).click(); page.on('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'ACK · Xác nhận đã đọc' }).click(); await expect(page.getByRole('region', { name: 'Bằng chứng cảnh báo' })).toContainText('ACKNOWLEDGED');
  expect(model.alert.state).toBe('ACKNOWLEDGED'); expect(model.posts[0].body).toEqual({ expected_version: 4 });
  await page.getByLabel('ID SNAPSHOT cảnh báo').fill(evidence); await page.getByLabel('Ghi nhận kiểm tra cảnh báo').fill('Đã xác minh SNAPSHOT'); await capture(page, info, 'alerts-evidence-synthetic');
  await page.getByRole('button', { name: 'Gửi bằng chứng resolve cảnh báo' }).click(); await expect(page.getByRole('region', { name: 'Bằng chứng cảnh báo' })).toContainText('RESOLVED');
  expect(model.posts[1].body).toEqual({ expected_version: 5, evidence_event_id: evidence, resolution_note: 'Đã xác minh SNAPSHOT' }); expect(model.pin.lifecycle).toBe('QUARANTINED'); expect(model.slot.service_state).toBe('BLOCKED'); expect(model.unexpected).toEqual([]);
});
test('battery timeout is uncertain across navigation, without duplicate POST', async ({ page }) => {
  await page.clock.install(); const model = await fixture(page); model.timeoutBattery = true; await login(page); await battery(page); page.once('dialog', dialog => dialog.accept());
  await page.getByLabel('Lý do kiểm tra pin').fill('Xác minh'); await page.getByLabel('ID SNAPSHOT pin', { exact: true }).fill(evidence); await page.getByRole('button', { name: 'Gửi yêu cầu xử lý pin' }).click(); await expect.poll(() => model.posts.length).toBe(1); await page.clock.fastForward(31_000);
  await expect(page.getByRole('region', { name: 'Bằng chứng xử lý pin' }).getByRole('alert')).toContainText('Yêu cầu quá thời gian chờ.'); await nav(page, 'Tổng quan vận hành'); await battery(page); await expect(page.getByRole('button', { name: 'Gửi yêu cầu xử lý pin' })).toBeDisabled(); expect(model.posts).toHaveLength(1); expect(model.unexpected).toEqual([]);
});
test('403 telemetry removes custody/detail instead of preserving out-of-scope values', async ({ page }) => {
  const model = await fixture(page); await login(page); await battery(page); model.denyTelemetry = true; await page.getByRole('region', { name: 'Chi tiết pin kỹ thuật' }).getByRole('button', { name: 'Tải lại', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Chi tiết pin kỹ thuật' })).toHaveCount(0); await expect(page.getByRole('alert')).toContainText('Backend đã từ chối'); expect(model.unexpected).toEqual([]);
});
test('late 403 from an unmounted pin detail cannot clear the new selected pin', async ({ page }) => {
  const model = await fixture(page); model.extraPin = true; let release!: () => void; const pending = new Promise<void>(resolve => { release = resolve; }); let started = false;
  await page.route(`**/v1/batteries/${pinId}/telemetry?limit=1`, async route => { started = true; await pending; await route.fulfill({ status: 403, json: { code: 'STATION_FORBIDDEN' } }); });
  await login(page); await battery(page); await expect.poll(() => started).toBe(true); await page.getByRole('button', { name: 'Kiểm tra BMS PIN-KỸ-THUẬT-B', exact: true }).click(); await expect(page.getByRole('region', { name: 'Chi tiết pin kỹ thuật' }).getByRole('heading', { name: 'PIN-KỸ-THUẬT-B', exact: true })).toBeVisible();
  const oldResponse = page.waitForResponse(response => response.url().includes(pinId + '/telemetry?limit=1')); release(); await oldResponse;
  await expect(page.getByRole('region', { name: 'Chi tiết pin kỹ thuật' }).getByRole('heading', { name: 'PIN-KỸ-THUẬT-B', exact: true })).toBeVisible(); expect(model.unexpected).toEqual([]);
});
test('dashboard loading remains explicit while its scoped projection is pending', async ({ page }) => {
  const model = await fixture(page); let release!: () => void; const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/v1/dashboard', async route => { await pending; await route.fulfill({ json: { online_stations: 1, offline_stations: 0, open_alerts: 1, review_swaps: 0, as_of: new Date().toISOString() } }); });
  await login(page); await expect(page.getByText('Đang tải dữ liệu mới nhất…', { exact: true }).first()).toBeVisible();
  const metric = page.locator('.metric-card').filter({ hasText: 'Trạm online' }); await expect(metric).toContainText('—'); release(); await expect(metric.locator('strong')).toHaveText('1'); expect(model.unexpected).toEqual([]);
});
