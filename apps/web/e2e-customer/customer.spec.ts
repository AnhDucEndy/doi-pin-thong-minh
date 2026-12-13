import { test, expect } from '@playwright/test';
import { capture, fixture, login, sessions, stationId, swap, swapId } from './fixtures';

test('landing, station projection/detail and Customer restrictions at desktop and mobile', async ({ page }, info) => {
  const model = await fixture(page); await page.setViewportSize({ width: 1365, height: 960 }); await login(page);
  await expect(page.getByText('Trạm Đại học · API fixture', { exact: true })).toBeVisible();
  await expect(page.getByText('Hiện chưa có pin đủ điều kiện cấp.')).toBeVisible();
  await expect(page.getByText('Mất kết nối', { exact: true })).toBeVisible();
  const nav = page.getByRole('navigation');
  for (const name of ['Tài khoản', 'Pin và BMS', 'Thiết bị và IoT']) await expect(nav.getByRole('button', { name, exact: true })).toHaveCount(0);
  await capture(page, info, 'stations-desktop-synthetic');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('button', { name: 'Xem chi tiết trạm Trạm Đại học', exact: false }).click();
  await expect(page.getByRole('region', { name: 'Chi tiết trạm' })).toContainText('4 pin khả dụng');
  await capture(page, info, 'stations-mobile-synthetic');
  await page.getByRole('button', { name: 'Đổi pin tại trạm này →' }).click();
  await expect(page.getByLabel('Trạm xác thực')).toHaveValue(stationId);
  expect(model.unexpected).toEqual([]); expect(model.posts).toEqual([]);
});

test('empty stations, active swaps and history present useful empty states', async ({ page }) => {
  const model = await fixture(page); model.stations = []; await login(page);
  await expect(page.getByText('Chưa có trạm trong mạng lưới.')).toBeVisible();
  await sessions(page); await expect(page.getByRole('button', { name: 'Cấp QR một lần' })).toBeDisabled();
  await expect(page.getByText('Bạn chưa có phiên đang hoạt động.', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Lịch sử đổi pin', exact: true }).click();
  await expect(page.getByText('Chưa có giao dịch đã kết thúc trong trang này.')).toBeVisible();
  expect(model.unexpected).toEqual([]);
});

test('QR expiry uses server expiry and waits for device verification without actuation', async ({ page }) => {
  await page.clock.install(); const model = await fixture(page); model.qrTtl = 2;
  await login(page); await sessions(page); await page.getByRole('button', { name: 'Cấp QR một lần', exact: true }).click();
  await expect(page.getByAltText('QR xác thực một lần')).toBeVisible();
  expect(model.posts[0].body).toEqual({ station_id: stationId });
  await page.clock.fastForward(3100);
  await expect(page.getByText('QR đã hết hạn trên đồng hồ trình duyệt.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cấp QR mới' })).toBeEnabled();
  expect(model.posts).toHaveLength(1);
  model.current = swap();
  await page.getByRole('button', { name: 'Làm mới danh sách' }).click();
  await expect(page.getByRole('button', { name: 'Giữ pin và hai ngăn' })).toBeVisible();
  await expect(page.getByAltText('QR xác thực một lần')).toHaveCount(0);
  expect(model.unexpected).toEqual([]);
});

test('reserve, explicit consent, payment and both handover steps follow Backend fields', async ({ page }, info) => {
  const model = await fixture(page); model.current = swap(); await page.setViewportSize({ width: 1365, height: 960 });
  await login(page); await sessions(page);
  await page.getByRole('button', { name: 'Giữ pin và hai ngăn' }).click();
  await expect(page.getByRole('region', { name: 'Thanh toán mô phỏng' })).toContainText('9.000 VND');
  const consent = page.getByRole('button', { name: 'Đồng ý phí và thanh toán mô phỏng' });
  await expect(consent).toBeDisabled();
  await capture(page, info, 'reservation-desktop-synthetic');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await capture(page, info, 'reservation-mobile-synthetic');
  await page.getByRole('checkbox').check(); await consent.click();
  await expect(page.getByRole('region', { name: 'Thanh toán mô phỏng' })).toContainText('Đang xác minh');
  expect(model.posts.map(p => p.path)).toEqual([`/v1/swaps/${swapId}/reserve`, `/v1/swaps/${swapId}/consent`]);
  expect(model.posts[0].body).toEqual({ expected_version: 1 });
  expect(model.posts[1].body).toEqual({ expected_version: 2, quoted_amount_minor: 9000, currency: 'VND', accept: true });
  for (const post of model.posts) expect(post.key).toMatch(/^[0-9a-f-]{36}$/);
  model.payment.state = 'SUCCEEDED'; model.payment.provider_reference = 'SYNTHETIC-RECEIPT';
  model.current!.state = 'AWAITING_RETURN'; model.current!.version++;
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByRole('region', { name: 'Thanh toán mô phỏng' })).toContainText('chưa chứng minh bàn giao pin');
  await expect(page.getByRole('region', { name: 'Tiến trình đổi pin' })).toContainText('Chờ trả đúng pin cũ');
  await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất:', { exact: false })).toHaveCount(0);
  model.current!.state = 'RETURN_ACCEPTED'; model.current!.return_observed_at = '2026-12-07T01:02:00Z';
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByText('Backend đã xác minh pin cũ', { exact: false })).toBeVisible();
  model.current!.state = 'AWAITING_PICKUP';
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByText('Chờ lấy pin mới', { exact: false })).toBeVisible();
  model.current!.state = 'COMPLETED'; model.current!.pickup_observed_at = '2026-12-07T01:03:00Z'; model.current!.closed_at = model.current!.pickup_observed_at;
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất:', { exact: false })).toBeVisible();
  await capture(page, info, 'completed-mobile-synthetic');
  expect(model.posts).toHaveLength(2); expect(model.unexpected).toEqual([]);
});

test('Payment UNKNOWN and REVIEW_REQUIRED keep review, holds and no new mutation controls', async ({ page }, info) => {
  const model = await fixture(page); model.current = { ...swap('REVIEW_REQUIRED'), consented_at: '2026-12-07T01:01:00Z', return_observed_at: '2026-12-07T01:02:00Z', review_reason: 'COMMAND_TIMEOUT' }; model.payment.state = 'UNKNOWN';
  await page.setViewportSize({ width: 390, height: 844 }); await login(page); await sessions(page);
  await expect(page.getByRole('region', { name: 'Thanh toán mô phỏng' })).toContainText('Không thanh toán lại.');
  await expect(page.getByRole('region', { name: 'Tiến trình đổi pin' })).toContainText('Tài nguyên tiếp tục được giữ');
  await expect(page.getByRole('alert')).toContainText('Hết thời gian chờ');
  for (const name of ['Đồng ý phí và thanh toán mô phỏng', 'Đối soát cùng khoản thu', 'Hủy trước thanh toán']) await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0);
  await capture(page, info, 'review-unknown-mobile-synthetic');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(model.posts).toEqual([]); expect(model.unexpected).toEqual([]);
});

test('consent timeout remains uncertain across Customer navigation without retry', async ({ page }) => {
  await page.clock.install(); const model = await fixture(page); model.current = swap('RESERVED'); model.timeoutConsent = true;
  await login(page); await sessions(page); await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Đồng ý phí và thanh toán mô phỏng' }).click();
  await expect.poll(() => model.posts.length).toBe(1);
  await page.clock.fastForward(31_000);
  await expect(page.getByRole('alert')).toContainText('Yêu cầu quá thời gian chờ.');
  await expect(page.getByText('Kết quả xác nhận phí chưa xác định.', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Trạm và ngăn tủ', exact: true }).click(); await sessions(page);
  await expect(page.getByRole('button', { name: 'Đồng ý phí và thanh toán mô phỏng' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Hủy trước thanh toán' })).toBeDisabled();
  expect(model.posts).toHaveLength(1); expect(model.unexpected).toEqual([]);
});

test('expired reservation waits for Backend cancellation; explicit cancel preserves version and key', async ({ page }) => {
  const model = await fixture(page); model.current = { ...swap('RESERVED'), reservation_expires_at: new Date(Date.now() - 1000).toISOString() };
  await login(page); await sessions(page);
  await expect(page.getByText('Đã đến hạn trên đồng hồ trình duyệt.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Đồng ý phí và thanh toán mô phỏng' })).toBeDisabled();
  expect(model.current!.state).toBe('RESERVED'); expect(model.posts).toHaveLength(0);
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Hủy trước thanh toán' }).click();
  await expect(page.getByText('Backend đã xác nhận hủy phiên.', { exact: false })).toBeVisible();
  expect(model.posts[0].body).toEqual({ expected_version: 1, reason: 'Khách hủy trước thanh toán' });
  expect(model.posts[0].key).toBeTruthy(); expect(model.posts).toHaveLength(1);
});

test('reserve timeout waits for a fresh RESERVED projection before allowing consent, without reserve replay', async ({ page }) => {
  await page.clock.install(); const model = await fixture(page); model.current = swap(); model.timeoutReserve = true;
  await login(page); await sessions(page);
  await page.getByRole('button', { name: 'Giữ pin và hai ngăn' }).click();
  await expect.poll(() => model.posts.length).toBe(1);
  await page.clock.fastForward(31_000);
  await expect(page.getByRole('alert')).toContainText('Yêu cầu quá thời gian chờ.');
  await expect(page.getByRole('button', { name: 'Giữ pin và hai ngăn' })).toBeDisabled();
  model.current = { ...swap('RESERVED'), version: 2 };
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await page.getByRole('checkbox').check();
  await expect(page.getByRole('button', { name: 'Đồng ý phí và thanh toán mô phỏng' })).toBeEnabled();
  expect(model.posts).toHaveLength(1);
  expect(model.posts[0].path).toBe(`/v1/swaps/${swapId}/reserve`);
});

test('history cursor pagination and getSwap detail use server scope, including access denial', async ({ page }, info) => {
  const model = await fixture(page); const first = { ...swap('COMPLETED'),
    consented_at: '2026-12-07T01:01:00Z', return_observed_at: '2026-12-07T01:02:00Z',
    pickup_observed_at: '2026-12-07T01:03:00Z', closed_at: '2026-12-07T01:03:00Z' };
  model.payment.state = 'SUCCEEDED'; model.payment.provider_reference = 'SYNTHETIC-HISTORY-RECEIPT';
  const second = swap('CANCELLED', '20000000-0000-4000-8000-000000000002');
  model.history = [first]; model.nextCursor = first.id; model.historyNext = [second];
  await login(page); await sessions(page); await page.getByRole('button', { name: 'Lịch sử đổi pin', exact: true }).click();
  await page.getByRole('button', { name: 'Xem chi tiết →', exact: false }).first().click();
  await expect(page.getByRole('region', { name: 'Chi tiết phiên đổi pin' })).toContainText(first.id);
  await expect(page.getByRole('region', { name: 'Thanh toán mô phỏng' })).toContainText('Đã thu phí');
  model.denyDetail = true;
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByRole('alert')).toContainText('không có quyền');
  await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất:', { exact: false })).toHaveCount(0);
  model.denyDetail = false;
  await page.getByRole('button', { name: 'Tải lại trạng thái phiên' }).click();
  await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất:', { exact: false })).toBeVisible();
  await page.setViewportSize({ width: 1365, height: 960 }); await capture(page, info, 'history-desktop-synthetic');
  await page.getByRole('button', { name: 'Trang tiếp', exact: true }).click();
  await expect(page.getByText('Trang 2', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Trang tiếp', exact: true })).toBeDisabled();
  expect(model.historyQueries).toContain(`?active=false&limit=10&cursor=${first.id}`);
  model.denyDetail = true;
  await page.getByRole('button', { name: 'Xem chi tiết →', exact: false }).first().click();
  await expect(page.getByRole('alert')).toContainText('không có quyền');
  await expect(page.getByRole('region', { name: 'Chi tiết phiên đổi pin' }).getByText('Backend đã xác nhận hủy phiên.', { exact: false })).toHaveCount(0);
  await page.getByRole('button', { name: 'Trang trước', exact: true }).click();
  await expect(page.getByText('Trang 1', { exact: true })).toBeVisible();
  expect(model.unexpected).toEqual([]);
});
