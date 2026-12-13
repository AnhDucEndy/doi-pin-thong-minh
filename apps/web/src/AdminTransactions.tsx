import { useCallback, useState } from 'react';
import type { Api, Page } from './api';
import type { PaymentRecord, Swap } from './customerModel';
import { dateTime, money, paymentLabels, swapLabels } from './customerModel';
import { Feedback, useResource } from './CustomerUI';
import { ActionFeedback, AdminHeading, useAdminAction } from './AdminUI';
import { SwapProgress } from './SwapProgress';

export function AdminTransactions({ api }: { api: Api }) {
  const [filter, setFilter] = useState('active'), [cursors, setCursors] = useState<(string | null)[]>([null]), [selected, setSelected] = useState('');
  const cursor = cursors[cursors.length - 1];
  const load = useCallback(() => api<Page<Swap>>('/v1/swaps?limit=20' + (filter === 'all' ? '' : '&active=' + (filter === 'active')) + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')), [api, filter, cursor]);
  const swaps = useResource('admin-swaps:' + filter + ':' + cursor, load, filter === 'active' ? 3000 : 0);
  return <section className="admin-space"><AdminHeading eyebrow="GIAO DỊCH & KHOẢN THU" title="Giao dịch đổi pin" description="Trạng thái giao nhận và trạng thái khoản thu là hai kết quả riêng. Không suy bàn giao từ thu phí thành công." refresh={swaps.refresh}/>
    <label className="filter-control">Phạm vi phiên<select value={filter} onChange={event => { setFilter(event.target.value); setCursors([null]); setSelected(''); }}><option value="active">Đang hoạt động</option><option value="closed">Đã kết thúc</option><option value="all">Tất cả</option></select></label>
    <Feedback loading={swaps.loading} error={swaps.error} retry={swaps.refresh} empty={!swaps.data?.items.length && 'Không có phiên trong trang đang xem.'}/>
    <div className="card table-scroll" tabIndex={0} role="region" aria-label="Bảng giao dịch"><table><thead><tr><th>Mã phiên / trạm</th><th>Trạng thái đổi</th><th>Phí</th><th>Tạo lúc</th><th>Chi tiết</th></tr></thead><tbody>{swaps.data?.items.map(swap => <tr key={swap.id}><td><code>{swap.id}</code><small className="row-meta">{swap.station_id}</small></td><td><span className="badge">{swapLabels[swap.state] ?? swap.state}</span></td><td>{money(swap.amount_minor, swap.currency)}</td><td>{dateTime(swap.created_at)}</td><td><button onClick={() => setSelected(swap.id)}>Xem giao dịch {swap.id}</button></td></tr>)}</tbody></table></div>
    <div className="pagination"><button disabled={cursors.length === 1 || swaps.loading} onClick={() => { setCursors(previous => previous.slice(0, -1)); setSelected(''); }}>Trang trước</button><span>Trang {cursors.length} · tối đa20 phiên theo thứ tự API</span><button disabled={!swaps.data?.next_cursor || swaps.loading || !!swaps.error} onClick={() => { setCursors(previous => [...previous, swaps.data!.next_cursor]); setSelected(''); }}>Trang tiếp</button></div>
    {selected && <AdminTransactionDetail key={selected} api={api} id={selected}/>}
  </section>;
}
function AdminTransactionDetail({ api, id }: { api: Api; id: string }) {
  const load = useCallback(() => api<Swap>('/v1/swaps/' + id), [api, id]); const detail = useResource('admin-swap:' + id, load, 3000); const swap = detail.data;
  return <section className="card" aria-label="Chi tiết giao dịch Admin"><AdminHeading eyebrow="THEO TRẠNG THÁI HỆ THỐNG" title="Chi tiết giao dịch" refresh={detail.refresh}/><Feedback loading={detail.loading} error={detail.error} retry={detail.refresh}/>{swap && <><dl className="detail-grid"><div><dt>Mã phiên</dt><dd>{swap.id}</dd></div><div><dt>Trạm</dt><dd>{swap.station_id}</dd></div><div><dt>Phí được chốt</dt><dd>{money(swap.amount_minor, swap.currency)}</dd></div><div><dt>Phiên bản</dt><dd>{swap.version}</dd></div></dl><SwapProgress swap={swap}/>{swap.consented_at ? <AdminCharge api={api} id={id}/> : <p>Phiên chưa ghi nhận consent. Không tạo khoản thu từ màn Admin.</p>}</>}</section>;
}
function AdminCharge({ api, id }: { api: Api; id: string }) {
  const load = useCallback(() => api<PaymentRecord>(`/v1/swaps/${id}/payment`), [api, id]); const charge = useResource('admin-charge:' + id, load, 3000); const action = useAdminAction(api);
  const payment = charge.data;
  return <section className="payment-panel" aria-label="Khoản thu Admin"><h3>Khoản thu mô phỏng</h3><Feedback loading={charge.loading} error={charge.error} retry={charge.refresh}/><ActionFeedback api={api} action={action}/>{payment && <><strong className="quote-amount">{money(payment.amount_minor, payment.currency)}</strong><p>{paymentLabels[payment.state] ?? payment.state} · {payment.state}</p><p>Mã khoản thu: {payment.id}</p><p>Biên nhận: {payment.provider_reference ?? 'Chưa có kết quả xác minh'}</p><p>Thu phí thành công không chứng minh bàn giao pin. UNKNOWN không phải từ chối thu; không tạo charge mới.</p>
    {['PENDING', 'UNKNOWN'].includes(payment.state) && <form onSubmit={event => { event.preventDefault(); const form = new FormData(event.currentTarget); if (!confirm('Query lại cùng khoản thu mô phỏng? Không tạo charge mới hoặc tự thay đổi trạng thái bàn giao.')) return; void action.run('charge:' + payment.id, `/v1/payments/${payment.id}/reconcile`, 'POST', { expected_version: payment.version, reason: form.get('reason') }).then(result => { if (result) charge.refresh(); }); }}><label>Lý do đối soát<input name="reason" required/></label><button disabled={action.busy || charge.loading || !!charge.error || action.blocked('charge:' + payment.id)}>Đối soát cùng khoản thu</button></form>}
  </>}</section>;
}
