import { useEffect, useRef, useState } from 'react';
import { ApiError, type Api } from './api';
import { customerMutations } from './customerMutations';
import { useNow } from './CustomerUI';
import { choices, facts, type Choice, type NDView } from './noDeliveryModel';

type Props = { api: Api; id: string; role: string; owner: string; view: NDView; refresh: () => void };
const statuses: Record<string,string> = {
  AVAILABLE: 'Có thể xác nhận', UNAVAILABLE: 'Chưa có bằng chứng hiện hành hoặc nguồn không còn hợp lệ',
  CONFIRMED: 'Đã xác nhận', REJECTED: 'Đã từ chối', EXPIRED: 'Lượt kiểm tra đã hết hạn',
  CONSUMED: 'Đã sử dụng', REVOKED: 'Đã thu hồi',
};
const display = (time: string) => new Date(time).toLocaleTimeString('vi-VN');
export function NoDelivery({ api, id, role, owner, view, refresh }: Props) {
  const now = useNow();
  const projection = view.recovery_confirmation;
  const op = view.operation ?? projection;
  const [serial, setSerial] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  const sending = useRef(false);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const journal = customerMutations(api);
  const slot = 'nd:' + id;
  const attempt = journal.attempts.get(slot);
  const { sim, tech, customer, deadline, rejected, expired } = facts(view, now);
  const ctx = view.operation;
  const cert = view.certificate;
  const customerRole = role === 'CUSTOMER';
  const options = choices(view, id, role, owner, serial, note, now);
  const path = '/v1/swaps/' + encodeURIComponent(id) + '/recovery/';
  const receipt = sim?.id ?? projection?.receipt_id;
  const invalid = cert && (cert.swap_id !== id || cert.operation_id !== op?.operation_id ||
    cert.context_hash !== op?.context_hash || cert.case_id !== view.case_id || cert.serial !== op?.expected_serial ||
    cert.receipt_id !== receipt || cert.receipt_hash !== sim?.payload_hash ||
    cert.technician_attestation_id !== tech?.id || cert.customer_attestation_id !== customer?.id ||
    view.new_pin_delivered !== 'NO' || rejected);
  async function send(choice?: Choice) {
    if (sending.current) return;
    sending.current = true; setBusy(true); setError('');
    try {
      const current = await api<NDView>('/v1/swaps/' + encodeURIComponent(id) + (customerRole ? '' : '/recovery'));
      if (!alive.current) return;
      if (customerRole ? current.customer_id !== owner || current.id !== id : current.swap_id !== id)
        throw new Error('Phiên nằm ngoài phạm vi được phép.');
      if (choice) {
        if (!choices(current, id, role, owner, serial, note).some(d => JSON.stringify(d) === JSON.stringify(choice)))
          throw new Error('Phiên bản, quyền hoặc biên nhận đã đổi. Kiểm tra lại dữ liệu.');
        await journal.run(slot, path + choice.endpoint, choice.body, true);
      } else {
        await journal.replay(slot);
      }
      journal.attempts.delete(slot);
      if (alive.current) setSerial('');
    } catch (e) {
      if (alive.current) setError((e instanceof ApiError ? e.code + ' · ' : '') + (e as Error).message);
    } finally {
      sending.current = false;
      if (alive.current) { setBusy(false); refresh(); }
    }
  }
  if (customerRole ? !projection || view.customer_id !== owner || view.id !== id : view.swap_id !== id) return null;
  if (!op && !options.length && !attempt) return null;
  return <section className="card nd-panel" aria-label="Xác minh chưa giao pin">
    <span className="eyebrow">RECOVERY 0.3 · KIỂM TRA CHỈ ĐỌC</span>
    <h3>{op ? 'Xác minh chưa giao pin ' + op.expected_serial : 'Kiểm tra việc chưa giao pin mới'}</h3>
    {ctx && <div className={'guide ' + (invalid || rejected || expired || (cert && Date.parse(cert.valid_until) <= now) ? 'stop' : '')}>
      <strong>{invalid ? 'Dừng để đối soát chứng nhận' : rejected ? 'Có lời chứng từ chối' :
        cert ? (Date.parse(cert.valid_until) > now ? 'Quản trị viên kiểm tra yêu cầu hoàn tiền' : 'Chứng nhận hết hạn') :
        expired ? 'Lượt kiểm tra đã hết hạn' : !sim ? 'Chờ thiết bị kiểm tra ngăn cấp' :
        deadline <= now ? 'Bằng chứng đã cũ' : !tech && !customer ? 'Chờ kỹ thuật viên và khách hàng' :
        !tech ? 'Chờ kỹ thuật viên' : !customer ? 'Chờ khách hàng' : 'Kỹ thuật viên kiểm tra để cấp chứng nhận'}</strong>
      {cert && !invalid && <span>Còn {Math.max(0,Math.ceil((Date.parse(cert.valid_until)-now)/1000))} giây</span>}
      {!cert && !sim && <span>Còn {Math.max(0,Math.ceil((Date.parse(ctx.expires_at)-now)/1000))} giây</span>}
    </div>}
    <p>Chỉ xác nhận pin cấp chưa được giao cho khách. ACK không chứng minh giao nhận. Thao tác này không hoàn tiền, trả pin cũ hoặc mở ngăn.</p>
    {op && <>
      <p>Phiên <code>{id}</code> · {expired ? 'Lượt kiểm tra đã hết hạn' : 'Hết hạn lúc ' + display(op.expires_at)}</p>
      <details><summary>Mã lượt kiểm tra</summary><code>{op.operation_id}</code></details>
      {projection && <p role="status">{statuses[projection.confirmation_status] ?? 'Chưa rõ trạng thái'}</p>}
      {ctx && <>
        <p>Hồ sơ v{view.version} · Pin mới đã giao: {view.new_pin_delivered} · Pin cũ: {view.old_pin_settled ? 'Đã xử lý' : 'Chưa xử lý'}</p>
        <ol className="nd-sources">{[sim, tech, customer].map((p, i) => <li key={i}>
          <strong>{['Simulator','Kỹ thuật viên','Khách hàng'][i]}</strong>
          <span>{!p ? 'Đang chờ' : !i ? 'Đã nhận biên nhận' : p.confirmed === true ? 'Đã xác nhận' : p.confirmed === false ? 'Đã từ chối' : 'Chưa rõ'}</span>
          {p && <small>{display(p.observed_at)}</small>}
        </li>)}</ol>
        {sim && !cert && <p role="status">{deadline > now ? 'Bằng chứng còn tối đa ' + Math.ceil((deadline-now)/1000) + ' giây' : 'Bằng chứng đã cũ. Không gia hạn. Chờ đủ điều kiện tạo lượt mới.'}</p>}
        {rejected && <p role="alert">Có từ chối. Giữ lịch sử và kiểm tra lại bằng ba nguồn mới.</p>}
        {ctx.created_by !== owner && role === 'TECHNICIAN' && <p>Chỉ kỹ thuật viên tạo lượt mới được chứng thực và yêu cầu cấp chứng nhận cho lượt đó.</p>}
        {cert && <div className="message"><strong>{invalid ? 'Chứng nhận mâu thuẫn hoặc không còn được xác nhận' :
          Date.parse(cert.valid_until) <= now ? 'Chứng nhận đã hết hạn' : 'Backend đã cấp chứng nhận'}</strong>
          <p>{cert.certificate_id} · hạn {display(cert.valid_until)}</p>
          <p>Backend kiểm tra lại hiệu lực và quyền tại thời điểm quyết định. Nếu đã có Refund, đối soát cùng yêu cầu sau khi có bằng chứng mới. UNKNOWN chỉ truy vấn.</p></div>}
        {!sim && !expired && role === 'TECHNICIAN' && <p>Trong Simulator, nhập <code>menu S01</code> với mã trạm thực tế. Chọn verify đúng lượt kiểm tra.</p>}
      </>}
      {receipt && <details><summary>Mã biên nhận</summary><code>{receipt}</code></details>}
      <details><summary>Ngữ cảnh và tham chiếu bằng chứng</summary>
        <pre>{JSON.stringify(customerRole ? projection : { context: ctx, proofs: view.proofs, certificate: cert }, null, 2)}</pre>
      </details>
    </>}
    {role === 'TECHNICIAN' && (!ctx || expired || rejected || (ctx.created_by === owner && !cert)) && <>
      <label>Ghi chú xác minh<input value={note} onChange={e=>setNote(e.target.value)} disabled={busy}/></label>
      {ctx && !tech && !expired && !rejected && ctx.created_by === owner &&
        <label>Serial pin cấp đã kiểm tra<input value={serial} onChange={e=>setSerial(e.target.value)} disabled={busy}/></label>}
      {serial && serial.trim() !== ctx?.expected_serial && <p role="alert">Serial không khớp. Dừng xác nhận và kiểm tra lại.</p>}
    </>}
    {error && <p role="alert">{error}</p>}
    <div className="customer-actions">{options.map(d=><button key={d.label} disabled={busy || !!attempt || (!customerRole && !note.trim())} onClick={()=>void send(d)}>{d.label}</button>)}
      {attempt?.state === 'uncertain' && <button disabled={busy} onClick={()=>void send()}>Đối chiếu yêu cầu chưa rõ bằng đúng khóa cũ</button>}
    </div>
  </section>;
}
