import { RefundPanel } from './Refund';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Api } from './api';
import { customerMutations } from './customerMutations';
import { Feedback, useNow, useResource } from './CustomerUI';
import { money, paymentLabels, remaining } from './customerModel';
import type { PaymentRecord, Swap } from './customerModel';

export function Payment({ api, role, swap, disabled = false, onChanged }: { api: Api; role: string; swap: Swap; disabled?: boolean; onChanged?: () => void }) {
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [agreedVersion, setAgreedVersion] = useState<number | null>(null);
  const alive = useRef(true); const journal = customerMutations(api); const now = useNow();
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const load = useCallback(() => swap.consented_at ? api<PaymentRecord>(`/v1/swaps/${swap.id}/payment`) : Promise.resolve(null), [api, swap.id, swap.consented_at]);
  const payment = useResource('payment:' + swap.id + ':' + swap.consented_at, load, swap.consented_at ? 3000 : 0);
  const attempt = journal.attempts.get('consent:' + swap.id);
  const expires = remaining(swap.reservation_expires_at, now);
  useEffect(() => { setError(''); }, [swap.id, swap.state]);
  const quoteReady = Number.isSafeInteger(swap.amount_minor) && (swap.amount_minor ?? 0) > 0 && swap.currency === 'VND';
  async function pay() {
    if (busy || disabled || attempt || agreedVersion !== swap.version || !quoteReady || expires == null || expires === 0 || swap.state !== 'RESERVED') return;
    setBusy(true); setError('');
    try {
      await journal.run<Swap>('consent:' + swap.id, `/v1/swaps/${swap.id}/consent`, {
        expected_version: swap.version, quoted_amount_minor: swap.amount_minor, currency: swap.currency, accept: true,
      });
    } catch (error) { if (alive.current) setError((error as Error).message); }
    finally { if (alive.current) { setBusy(false); onChanged?.(); payment.refresh(); } }
  }
  async function reconcile() {
    const record = payment.data; if (!record || busy) return;
    setBusy(true); setError('');
    try { await api(`/v1/payments/${record.id}/reconcile`, 'POST', { expected_version: record.version, reason: 'Admin yêu cầu query cùng intent mô phỏng' }, crypto.randomUUID()); }
    catch (error) { if (alive.current) setError((error as Error).message); }
    finally { if (alive.current) { setBusy(false); payment.refresh(); } }
  }
  return <section className="payment-panel" aria-label="Thanh toán mô phỏng"><span className="eyebrow">BƯỚC 02 · THU PHÍ TRƯỚC</span><h4>Thanh toán mô phỏng</h4>
    <div className="quote-amount">{money(swap.amount_minor, swap.currency)}</div><p>Phí do Backend chốt cho phiên này. Chỉ thanh toán mô phỏng, không dùng tiền thật.</p>
    <Feedback loading={!!swap.consented_at && payment.loading} error={error || payment.error} retry={() => { payment.refresh(); onChanged?.(); }}/>
    {busy && <p role="status">Đang gửi yêu cầu… Không gửi lặp.</p>}
    {role === 'CUSTOMER' && swap.state === 'RESERVED' && !swap.consented_at && <>
      <label className="consent-check"><input type="checkbox" checked={agreedVersion === swap.version} disabled={busy || disabled || !!attempt} onChange={event => setAgreedVersion(event.target.checked ? swap.version : null)}/><span>Tôi đồng ý phí {money(swap.amount_minor, swap.currency)} và thanh toán trước khi trả pin.</span></label>
      <button className="primary" disabled={disabled || busy || !!attempt || agreedVersion !== swap.version || !quoteReady || expires == null || expires === 0} onClick={() => void pay()}>Đồng ý phí và thanh toán mô phỏng</button>
      {!quoteReady && <p role="alert">Chưa có báo giá VND hợp lệ từ hệ thống. Không thể thanh toán.</p>}
      {attempt && <p role="status">{attempt.state === 'uncertain' ? 'Kết quả xác nhận phí chưa xác định. Tải lại trạng thái, không tạo khoản thu khác.' : 'Đã gửi xác nhận phí. Chờ trạng thái mới từ Backend.'}</p>}
    </>}
    {payment.data && <div className={'payment-result ' + (payment.data.state === 'UNKNOWN' ? 'attention' : '')}>
      <p><strong>{paymentLabels[payment.data.state] ?? 'Trạng thái khoản thu: ' + payment.data.state}</strong> <small>({payment.data.state})</small></p><p>Số tiền khoản thu: {money(payment.data.amount_minor, payment.data.currency)}</p>
      <p className="hint">Mã khoản thu: {payment.data.id}<br/>Biên nhận: {payment.data.provider_reference ?? 'Chưa có kết quả xác minh'}</p>
      {['CREATED', 'PENDING'].includes(payment.data.state) && <p>Đang chờ xác minh khoản thu. Không tạo khoản thu khác.</p>}
      {payment.data.state === 'UNKNOWN' && <p>Chưa rõ kết quả. Giữ tài nguyên, chờ Admin đối soát cùng khoản thu. Không thanh toán lại.</p>}
      {payment.data.state === 'FAILED' && <p>Thu phí bị từ chối. Backend quyết định trạng thái phiên và việc giải phóng tài nguyên.</p>}
      {payment.data.state === 'SUCCEEDED' && <p>Đã xác minh thu phí. Thanh toán thành công chưa chứng minh bàn giao pin; theo dõi tiến trình bên dưới.</p>}
      {role === 'ADMIN' && ['PENDING', 'UNKNOWN'].includes(payment.data.state) && <button disabled={busy} onClick={() => void reconcile()}>Đối soát cùng khoản thu</button>}
    </div>}
    {role === 'CUSTOMER' && payment.data && !payment.error && <RefundPanel api={api} payment={payment.data} role="CUSTOMER"/>}
  </section>;
}
