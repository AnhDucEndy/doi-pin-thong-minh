import { test, expect, type Page } from '@playwright/test';
import { capture } from '../e2e-admin/fixtures';

async function fixture(page: Page, role: string) {
  const requests: string[] = [];
  await page.route('**/v1/**', async route => {
    const url = new URL(route.request().url());
    requests.push(url.pathname);
    if (url.pathname === '/v1/auth/login') return route.fulfill({ json: {
      access_token: 'fixture-token', user: { id: role, username: role, role, state: 'ACTIVE', version: 1, created_at: '2026-12-07T00:00:00Z' },
    } });
    if (url.pathname === '/v1/auth/logout') return route.fulfill({ json: { ok: true } });
    if (url.pathname === '/v1/stations' || url.pathname === '/v1/users') return route.fulfill({ json: { items: [], next_cursor: null } });
    if (url.pathname === '/v1/dashboard') return route.fulfill({ json: { online_stations: 0, offline_stations: 0, open_alerts: 0, review_swaps: 0, as_of: '2026-12-07T00:00:00Z' } });
    // No fallback to any real API, including unknown feature requests.
    return route.fulfill({ status: 403, json: { code: 'FORBIDDEN' } });
  });
  await page.goto('/');
  await page.getByLabel('Tên tài khoản').fill(role);
  await page.getByLabel('Mật khẩu', { exact: true }).fill('fixture-only-password');
  const usersLoaded = role === 'ADMIN' ? page.waitForResponse(response => new URL(response.url()).pathname === '/v1/users') : Promise.resolve();
  await page.getByRole('button', { name: 'Đăng nhập →' }).click();
  await expect(page.getByRole('button', { name: 'Đăng xuất', exact: true })).toBeVisible();
  await usersLoaded;
  return requests;
}

for (const role of ['CUSTOMER', 'ADMIN', 'TECHNICIAN']) {
  test(`${role}: scoped navigation, in-memory session, logout and mobile layout`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const requests = await fixture(page, role);
    const nav = page.getByRole('navigation', { name: 'Chức năng theo vai trò' });
    await expect(nav.getByRole('button', { name: role !== 'CUSTOMER' ? 'Tổng quan vận hành' : 'Trạm và ngăn tủ' })).toHaveAttribute('aria-current', 'page');
    await expect(nav.getByRole('button', { name: 'Tài khoản', exact: true })).toHaveCount(role === 'ADMIN' ? 1 : 0);
    await expect(nav.getByRole('button', { name: 'Pin và BMS' })).toHaveCount(role === 'CUSTOMER' ? 0 : 1);
    await expect(nav.getByRole('button', { name: 'QR/RFID và giữ tài nguyên' })).toHaveCount(role === 'TECHNICIAN' ? 0 : 1);
    if (role === 'ADMIN') {
      await nav.getByRole('button', { name: 'Tài khoản', exact: true }).click();
      await expect(page.getByText('Chưa có tài khoản trong danh sách.')).toBeVisible();
    } else expect(requests).not.toContain('/v1/users');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
    await page.getByRole('button', { name: 'Đăng xuất', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Đăng nhập →' })).toBeVisible();
    await expect(nav).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole('button', { name: 'Đăng nhập →' })).toBeVisible();
  });
}

test('expired non-JSON session closes privileged screens', async ({ page }) => {
  await fixture(page, 'ADMIN');
  await page.route('**/v1/users**', route => route.fulfill({ status: 401, contentType: 'text/html', body: 'expired' }));
  await page.getByRole('button', { name: 'Tài khoản', exact: true }).click();
  await page.getByRole('button', { name: 'Tải lại', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Đăng nhập →' })).toBeVisible();
  await expect(page.getByRole('navigation')).toHaveCount(0);
});

test('access denial preserves the session and reports the error', async ({ page }) => {
  await fixture(page, 'ADMIN');
  await page.route('**/v1/users**', route => route.fulfill({ status: 403, json: { code: 'FORBIDDEN' } }));
  await page.getByRole('button', { name: 'Tài khoản', exact: true }).click();
  await page.getByRole('button', { name: 'Tải lại', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('không có quyền');
  await expect(page.getByRole('button', { name: 'Đăng xuất', exact: true })).toBeVisible();
});

test('late unauthorized response from old Admin session cannot close a new Technician session', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  // Register after the fixture handler, before login triggers the users read.
  await fixture(page, 'CUSTOMER');
  await page.getByRole('button', { name: 'Đăng xuất', exact: true }).click();
  await page.route('**/v1/auth/login', route => route.fulfill({ json: {
    access_token: 'admin-token', user: { id: 'admin', username: 'admin', role: 'ADMIN', state: 'ACTIVE', version: 1 },
  } }));
  await page.route('**/v1/users**', async route => {
    started = true; await pending;
    await route.fulfill({ status: 401, json: { code: 'SESSION_REVOKED' } });
  });
  await page.getByLabel('Tên tài khoản').fill('admin');
  await page.getByLabel('Mật khẩu', { exact: true }).fill('fixture-only-password');
  await page.getByRole('button', { name: 'Đăng nhập →' }).click();
  await expect.poll(() => started).toBe(true);
  await page.getByRole('button', { name: 'Đăng xuất', exact: true }).click();
  await page.route('**/v1/auth/login', route => route.fulfill({ json: {
    access_token: 'tech-token', user: { id: 'tech', username: 'tech', role: 'TECHNICIAN', state: 'ACTIVE', version: 1 },
  } }));
  await page.getByLabel('Tên tài khoản').fill('tech');
  await page.getByLabel('Mật khẩu', { exact: true }).fill('fixture-only-password');
  await page.getByRole('button', { name: 'Đăng nhập →' }).click();
  await expect(page.getByRole('heading', { name: 'Kỹ thuật viên', exact: true })).toBeVisible();
  const oldResponse = page.waitForResponse(response => new URL(response.url()).pathname === '/v1/users');
  release(); await oldResponse;
  await expect(page.getByRole('heading', { name: 'Kỹ thuật viên', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Đăng xuất', exact: true })).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('login has visible keyboard focus, skip navigation, readable hints and 320px layout', async ({ page }, info) => {
  await page.route('**/v1/**', route => route.fulfill({ status: 403, json: { code: 'FORBIDDEN' } }));
  await page.setViewportSize({ width: 320, height: 844 }); await page.goto('/');
  const username = page.getByLabel('Tên tài khoản'); await username.focus();
  await page.keyboard.press('Shift+Tab'); await page.keyboard.press('Shift+Tab');
  const skip = page.getByRole('link', { name: 'Đến nội dung chính' }); await expect(skip).toBeFocused();
  await expect(skip).toHaveCSS('outline-style', 'solid'); await expect(skip).toHaveCSS('outline-width', '3px');
  await page.keyboard.press('Enter'); await expect(page.locator('#main-content')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const contrast = await page.locator('.login-card .hint').evaluate(element => {
    const luminance = (color: string) => {
      const channels = color.match(/[\d.]+/g)!.slice(0, 3).map(Number).map(value => value / 255).map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4);
      return channels.reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
    };
    const a = luminance(getComputedStyle(element).color), b = luminance(getComputedStyle(element.closest('.card')!).backgroundColor);
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
  });
  expect(contrast).toBeGreaterThanOrEqual(4.5);
  await capture(page, info, 'login-mobile-synthetic'); await page.setViewportSize({ width: 1365, height: 900 }); await capture(page, info, 'login-desktop-synthetic');
});
