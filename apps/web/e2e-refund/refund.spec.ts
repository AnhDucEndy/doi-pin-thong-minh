import { test, expect } from '@playwright/test';
import { fixture as adminFixture, login as adminLogin, nav, swapid, pid } from '../e2e-admin/fixtures';
import { fixture as customerFixture, login as customerLogin, sessions, swap } from '../e2e-customer/fixtures';
const refund = () => ({ id: 'refund-fixture', payment_id: pid, requested_by: 'admin', provider_key: 'PRIVATE-INTENT-NOT-FOR-DISPLAY', provider_reference: null, state: 'UNKNOWN', amount_minor: 7300, verified_at: null, reason: 'Lý do công khai', version: 7, created_at: '2026-12-11T00:00:00Z' });
async function admin(page: any) {
  const base = await adminFixture(page); base.payment.state = 'SUCCEEDED';
  const model = { value: null as any, posts: [] as any[], status: 202, code: '', lost: false };
  await page.route('**/v1/**/refund', async route => {
    if (route.request().method() === 'GET') return route.fulfill({ status: model.value ? 200 : 404, json: model.value ?? { code: 'RESOURCE_NOT_FOUND' } });
    model.posts.push({ body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] });
    if (model.lost) return;
    if (model.status !== 202) return route.fulfill({ status: model.status, json: { code: model.code } });
    model.value = { ...refund(), state: 'REQUESTED' }; return route.fulfill({ status: 202, json: model.value });
  });
  await page.route('**/v1/refunds/*/reconcile', async route => { model.posts.push({ body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] }); model.value.version++; return route.fulfill({ status: 202, json: model.value }); });
  await page.route('**/v1/swaps/*/recovery', route => route.fulfill({ json: { state: 'OPEN', version: 1, new_pin_delivered: 'UNKNOWN', old_pin_settled: false } }));
  await adminLogin(page); await nav(page, 'Recovery'); await page.getByLabel('ID phiên', { exact: true }).fill(swapid); await page.getByRole('button', { name: 'Tra cứu trạng thái Backend' }).click();
  await expect(page.getByRole('region', { name: 'Thông tin hoàn tiền' })).toBeVisible(); return model;
}
test('Admin confirmation cancel/request and version binding; reconcile FAILED/UNKNOWN same identity', async ({ page }) => {
  const model = await admin(page); await page.getByLabel('Lý do hoàn tiền / đối soát công khai').fill('Kiểm tra hoàn');
  page.once('dialog', d => d.dismiss()); await page.getByRole('button', { name: 'Admin yêu cầu hoàn tiền' }).click(); expect(model.posts).toHaveLength(0);
  page.once('dialog', d => d.accept()); await page.getByRole('button', { name: 'Admin yêu cầu hoàn tiền' }).click(); await expect(page.getByText('Đã tiếp nhận yêu cầu, chưa xác nhận chi hoàn')).toBeVisible();
  expect(model.posts[0].body).toEqual({ expected_version: 3, reason: 'Kiểm tra hoàn' }); expect(model.posts[0].key).toMatch(/^[0-9a-f-]{36}$/);
  for (const state of ['UNKNOWN', 'FAILED']) { model.value.state = state; await page.getByRole('button', { name: 'Tải lại khoản hoàn', exact: true }).click(); page.once('dialog', d => d.accept()); await page.getByRole('button', { name: 'Admin đối soát cùng khoản hoàn' }).click(); await expect.poll(() => model.posts.length).toBe(state === 'UNKNOWN' ? 2 : 3); }
  expect(model.posts[1].body.expected_version).toBe(7); expect(model.posts[2].body.expected_version).toBe(8);
});
for (const [status, code] of [[403, 'FORBIDDEN'], [409, 'REFUND_RETRY_NOT_AUTHORIZED'], [422, 'REFUND_EVIDENCE_REQUIRED']] as const) test('contract error ' + status, async ({ page }) => {
  const model = await admin(page); model.status = status; model.code = code; await page.getByLabel('Lý do hoàn tiền / đối soát công khai').fill('Kiểm tra'); page.once('dialog', d => d.accept()); await page.getByRole('button', { name: 'Admin yêu cầu hoàn tiền' }).click(); await expect(page.getByRole('alert')).toBeVisible(); expect(model.posts).toHaveLength(1);
});
test('lost response blocks duplicate financial submit and refreshes server truth', async ({ page }) => {
  await page.clock.install(); const model = await admin(page); model.lost = true; await page.getByLabel('Lý do hoàn tiền / đối soát công khai').fill('Kiểm tra'); page.once('dialog', d => d.accept()); await page.getByRole('button', { name: 'Admin yêu cầu hoàn tiền' }).click(); await expect.poll(() => model.posts.length).toBe(1); await page.clock.fastForward(31000); await expect(page.getByRole('button', { name: 'Admin yêu cầu hoàn tiền' })).toBeDisabled(); expect(model.posts).toHaveLength(1);
});
test('Customer projection read-only, SUCCEEDED never closes swap and private intent not rendered', async ({ page }) => {
  const base = await customerFixture(page); base.current = { ...swap('REVIEW_REQUIRED'), consented_at: '2026-12-11T00:00:00Z' };
  await page.route('**/v1/payments/*/refund', route => route.fulfill({ json: { ...refund(), state: 'SUCCEEDED', provider_reference: 'PUBLIC-REFERENCE' } }));
  await customerLogin(page); await sessions(page); const panel = page.getByRole('region', { name: 'Thông tin hoàn tiền' }); await expect(panel).toContainText('7.300 VND'); await expect(panel).toContainText('PUBLIC-REFERENCE'); await expect(panel).not.toContainText('PRIVATE-INTENT'); await expect(panel.getByRole('button', { name: /Admin/ })).toHaveCount(0); await expect(page.getByText('Đổi pin mô phỏng đã hoàn tất:', { exact: false })).toHaveCount(0);
});
for (const state of ['REQUESTED', 'PENDING', 'UNKNOWN', 'FAILED']) test('Customer read-only state ' + state, async ({ page }) => {
  const base = await customerFixture(page); base.current = { ...swap('REVIEW_REQUIRED'), consented_at: '2026-12-11T00:00:00Z' };
  await page.route('**/v1/payments/*/refund', route => route.fulfill({ json: { ...refund(), state } }));
  await customerLogin(page); await sessions(page); const panel = page.getByRole('region', { name: 'Thông tin hoàn tiền' }); await expect(panel).toContainText(state); await expect(panel.getByRole('button', { name: /Admin/ })).toHaveCount(0);
  if (state === 'UNKNOWN') await expect(panel).toContainText('không coi là thất bại');
});
test('Customer ownership denial clears Refund projection and offers no mutation', async ({ page }) => {
  const base = await customerFixture(page); base.current = { ...swap('REVIEW_REQUIRED'), consented_at: '2026-12-11T00:00:00Z' };
  await page.route('**/v1/payments/*/refund', route => route.fulfill({ status: 403, json: { code: 'FORBIDDEN' } }));
  await customerLogin(page); await sessions(page); const panel = page.getByRole('region', { name: 'Thông tin hoàn tiền' }); await expect(panel.getByRole('alert')).toContainText('không có quyền'); await expect(panel).not.toContainText('7.300'); await expect(panel.getByRole('button', { name: /Admin/ })).toHaveCount(0);
});

test('REQUESTED requires explicit replacement decision on the original refund',async({page})=>{
  const model=await admin(page);
  model.value={...refund(),state:'REQUESTED'};
  await page.getByRole('button',{name:'Tải lại khoản hoàn',exact:true}).click();
  await expect(page.getByText(/Chỉ được đối soát khi có chứng nhận thay thế/)).toBeVisible();
  expect(model.posts).toHaveLength(0);
  await page.getByLabel('Lý do hoàn tiền / đối soát công khai').fill('Đối chiếu chứng nhận');
  page.once('dialog',d=>d.accept());
  await page.getByRole('button',{name:'Đối soát chứng nhận thay thế'}).click();
  await expect.poll(()=>model.posts.length).toBe(1);
  expect(model.posts[0].body).toEqual({expected_version:7,reason:'Đối chiếu chứng nhận'});
});
