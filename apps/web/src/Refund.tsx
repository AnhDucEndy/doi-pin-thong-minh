import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './api';
import type { Api } from './api';
import type { PaymentRecord, Swap } from './customerModel';
import { dateTime, money } from './customerModel';
import { Feedback, useResource } from './CustomerUI';
import { ActionFeedback, useAdminAction } from './AdminUI';

export type RefundView = { id: string; payment_id: string; requested_by: string; provider_key: string; provider_reference: string | null; state: string; amount_minor: number; verified_at: string | null; reason: string; version: number; created_at: string };
export const refundLabels: Record<string, string> = { REQUESTED: 'Đã tiếp nhận yêu cầu, chưa xác nhận chi hoàn', PENDING: 'Đang xử lý khoản hoàn', UNKNOWN: 'Chưa xác định kết quả hoàn tiền', FAILED: 'Backend xác nhận lần hoàn thất bại', SUCCEEDED: 'Đã xác minh hoàn tiền thành công' };
export function refundDecision(payment: PaymentRecord, refund: RefundView | null, reason: string) {
  if (!reason.trim()) throw new Error('Cần lý do công khai cho khách hàng.');
  if (refund?.state === 'SUCCEEDED') throw new Error('Khoản hoàn đã thành công.');
  return { path: refund ? `/v1/refunds/${refund.id}/reconcile` : `/v1/payments/${payment.id}/refund`,
    body: { expected_version: refund ? refund.version : payment.version, reason: reason.trim() } };
}
export function RefundForSwap({ api, id }: { api: Api; id: string }) {
  const load = useCallback(async () => { const swap = await api<Swap>('/v1/swaps/' + id); return swap.consented_at ? api<PaymentRecord>(`/v1/swaps/${id}/payment`) : null; }, [api, id]);
  const payment = useResource('refund-payment:' + id, load);
  return <><Feedback loading={payment.loading} error={payment.error} retry={payment.refresh}/>{payment.data && !payment.error && <RefundPanel api={api} payment={payment.data} role="ADMIN" refreshPayment={payment.refresh}/>}</>;
}
export function RefundPanel({ api, payment, role, refreshPayment }: { api: Api; payment: PaymentRecord; role: string; refreshPayment?: () => void }) {
  if (!['ADMIN', 'CUSTOMER'].includes(role)) return null;
  return <RefundContent key={payment.id} api={api} payment={payment} role={role} refreshPayment={refreshPayment}/>;
}
function RefundContent({ api, payment, role, refreshPayment }: { api: Api; payment: PaymentRecord; role: string; refreshPayment?: () => void }) {
  const load = useCallback(async () => { try { return await api<RefundView>(`/v1/payments/${payment.id}/refund`); } catch (error) { if (error instanceof ApiError && error.status === 404) return null; throw error; } }, [api, payment.id]);
  const read = useResource('refund:' + payment.id, load); const action = useAdminAction(api);
  const [reason, setReason] = useState(''); const [failure, setFailure] = useState(''); const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const refund = read.data;
  const operation = refund ? `refund-reconcile:${refund.id}:${refund.version}` : 'refund-request:' + payment.id;
  async function submit() {
    if (read.loading || read.error || action.busy || action.blocked(operation)) return;
    const message = refund?.state === 'REQUESTED' ? 'Chỉ đối soát khi có chứng nhận thay thế hợp lệ và lần đầu chưa từng được nhận xử lý. Máy chủ xác minh. Không gửi lại yêu cầu hoàn.' : refund?.state === 'FAILED' ? 'Đối soát mới cho cùng Refund FAILED. Backend quyết định permit/retry; không tạo intent mới.' : refund ? 'Đối soát cùng Refund. UNKNOWN chỉ query; không tự retry hoàn tiền.' : 'Yêu cầu hoàn toàn bộ khoản thu. Backend kiểm eligibility, nguồn bằng chứng và authority.';
    if (!confirm(message + '\nLý do hiển thị cho khách: ' + reason)) return;
    const decision = refundDecision(payment, refund, reason);
    await action.run(operation, decision.path, 'POST', decision.body);
    if (alive.current) { setFailure(''); read.refresh(); refreshPayment?.(); }
  }
  return <section className="payment-panel" aria-label="Thông tin hoàn tiền"><h3>Hoàn tiền mô phỏng</h3>
    <Feedback loading={read.loading} error={read.error} retry={read.refresh}/>
    {role === 'ADMIN' && <ActionFeedback api={api} action={action}/>}<Feedback error={failure}/>
    {!read.loading && !read.error && !refund && <p>Chưa có khoản hoàn được ghi nhận (404). Đây không phải kết quả hoàn thất bại.</p>}
    {refund && !read.error && <><strong>{refundLabels[refund.state] ?? 'Trạng thái chưa được hỗ trợ: ' + refund.state}</strong><p>{money(refund.amount_minor, payment.currency)} · {refund.state}</p><dl className="detail-grid"><div><dt>Mã khoản hoàn</dt><dd>{refund.id}</dd></div><div><dt>Tạo lúc</dt><dd>{dateTime(refund.created_at)}</dd></div><div><dt>Xác minh lúc</dt><dd>{dateTime(refund.verified_at)}</dd></div><div><dt>Tham chiếu</dt><dd>{refund.provider_reference ?? 'Chưa có'}</dd></div></dl><p>Lý do công khai: {refund.reason}</p>
      {refund.state === 'REQUESTED' && <p>Chỉ được đối soát khi có chứng nhận thay thế hợp lệ và lần xử lý đầu tiên chưa từng được nhận. Máy chủ kiểm tra cả hai điều kiện. Không gửi lại khoản hoàn.</p>}
      {refund.state === 'UNKNOWN' && <p>Kết quả chưa rõ; không coi là thất bại hoặc chắc chắn chưa hoàn tiền. Không gửi khoản hoàn mới.</p>}
      {refund.state === 'FAILED' && <p>Một lần hoàn được xác nhận thất bại. Chỉ quyết định đối soát Admin mới có thể được Backend xem xét cho phép retry; không có nút gửi lại intent.</p>}</>}
    <p className="hint">HTTP202 chỉ tiếp nhận yêu cầu/job. Refund SUCCEEDED không có nghĩa phiên COMPLETED, pin đã bàn giao, holds được giải phóng hoặc bù trừ đã đóng.</p>
    <button onClick={() => { read.refresh(); refreshPayment?.(); }}>Tải lại khoản hoàn</button>
    {role === 'ADMIN' && !read.error && !read.loading && (refund ? ['REQUESTED', 'PENDING', 'UNKNOWN', 'FAILED'].includes(refund.state) : payment.state === 'SUCCEEDED') && <form onSubmit={event => { event.preventDefault(); void submit().catch(error => { if (alive.current) setFailure((error as Error).message); }); }}>
      <label>Lý do hoàn tiền / đối soát công khai<input value={reason} onChange={event => setReason(event.target.value)} required/><small>Khách hàng có thể đọc lý do. Không nhập secret hoặc ghi chú riêng.</small></label>
      <p>Form không chứng minh đủ điều kiện hoàn. Backend chọn và xác minh proof/certificate/authority; activation mặc định tắt.</p>
      <button className="primary" disabled={!reason.trim() || action.busy || action.blocked(operation)}>{refund?.state === 'REQUESTED' ? 'Đối soát chứng nhận thay thế' : refund ? 'Admin đối soát cùng khoản hoàn' : 'Admin yêu cầu hoàn tiền'}</button>
    </form>}
  </section>;
}
