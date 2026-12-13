import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, type Api } from './api';
import { customerMutations } from './customerMutations';
import { Feedback, useNow, useResource } from './CustomerUI';
import { decisions, explanations, protocol, type Decision, type View } from './compensationModel';

const sources: Record<string,string> = {
  SIMULATOR: 'Mô phỏng', TECHNICIAN: 'Kỹ thuật viên', CUSTOMER: 'Khách hàng',
  AUTHORIZATION: 'Cấp phép trả pin', TERMINAL_ACK: 'Phản hồi kết thúc từ thiết bị',
};
type Props = { api: Api; id: string; role: string; owner: string; onChange?: () => void };

export function Compensation({ api, id, role, owner, onChange }: Props) {
  const customer = role === 'CUSTOMER';
  const root = '/v1/swaps/' + encodeURIComponent(id);
  const path = root + (customer ? '' : '/recovery');
  const get = useCallback(async () => {
    const view = await api<View>(path);
    if (customer ? view.id !== id || !owner || view.customer_id !== owner : view.swap_id !== id)
      throw new ApiError('Phiên nằm ngoài phạm vi truy cập.', 'FORBIDDEN', 403);
    return view;
  }, [api, path, id, owner, customer]);
  const read = useResource(path, get, 1500);
  const now = useNow();
  const [note, setNote] = useState('');
  const [failure, setFailure] = useState('');
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  const writing = useRef(false);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const journal = customerMutations(api);
  const slot = 'compensation:' + id.toLowerCase();
  const attempt = journal.attempts.get(slot);
  const view = read.data;
  const projection = customer ? view?.compensation_confirmation : undefined;
  const proofs = view?.protocol_version === protocol && Array.isArray(view.proofs) ? view.proofs : [];
  const has = (kind: string) => proofs.some(p => p.source_kind === kind);
  const stage = projection?.stage ?? (view?.returning ? (has('POST_SIMULATOR') ? 'POST' : 'PRE') : 'POSSESSION');
  const serial = projection?.old_serial ?? view?.old_serial;
  const closed = view?.state === 'RESOLVED' || view?.state === 'CLOSED_COMPENSATED' || projection?.closed;
  const expired = view?.expires_at && Date.parse(view.expires_at) <= now;
  const options = view ? decisions(view, id, role, owner, note, now) : [];
  async function submit(choice?: Decision) {
    if (writing.current || !view || read.error || read.loading) return;
    writing.current = true;
    setBusy(true); setFailure('');
    try {
      if (choice) {
        const fresh = await get();
        if (!alive.current) return;
        const same = decisions(fresh, id, role, owner, note).some(d => JSON.stringify(d) === JSON.stringify(choice));
        if (!same || fresh.version !== view.version || fresh.compensation_confirmation?.stage !== projection?.stage ||
            (fresh.compensation_confirmation?.old_serial ?? fresh.old_serial) !== serial)
          throw new Error('Bằng chứng hoặc phiên bản đã đổi. Hãy kiểm tra lại trước khi quyết định.');
        await journal.run(slot, root + '/recovery/' + choice.endpoint, choice.body, true);
      } else {
        await journal.replay(slot);
      }
      journal.attempts.delete(slot);
      if (alive.current) setNote('');
    } catch (err) {
      if (alive.current) setFailure((err instanceof ApiError ? err.code + ' · ' : '') + (err as Error).message);
    } finally {
      writing.current = false;
      if (alive.current) { setBusy(false); read.refresh(); onChange?.(); }
    }
  }
  const rejected = proofs.some(p => p.confirmed === false) || projection?.confirmed === false;
  return <section className="payment-panel" aria-label="Bù trừ pin cũ" style={{overflowWrap:'anywhere'}}>
    <div className="section-heading"><h3>Bù trừ pin cũ</h3>
      <button disabled={busy || read.loading} onClick={read.refresh}>Cập nhật bằng chứng</button></div>
    <Feedback error={read.error || failure} loading={!view && read.loading}/>
    {view && !read.error && <>
      <p><strong>{serial || 'Kiểm tra pin cũ'}</strong> · {view.state ?? 'Chưa bắt đầu'} · v{view.version}</p>
      {closed ? <p className="message">Đã kết thúc bù trừ. Không giao pin mới. Trạng thái khóa trạm cần được kiểm tra riêng.</p>
        : serial && <p className="message" aria-live="polite"><strong>{stage}</strong> · {explanations[stage]}</p>}
      {projection && <p role="status">{projection.confirmed === true ? 'Bạn đã xác nhận đúng.' :
        projection.confirmed === false ? 'Bạn đã từ chối xác nhận.' : projection.receipt_id ? 'Chưa xác nhận.' : 'Đang chờ biên nhận.'}</p>}
      {!closed && <p className="hint">Bằng chứng có hạn 15 giây, kể cả PRE. Máy chủ kiểm tra thời hạn. Chỉ xác nhận điều bạn trực tiếp kiểm tra.</p>}
      {rejected && <p role="alert">Có lời chứng từ chối. Dừng và đối soát với nhân viên.</p>}
      {!closed && expired && <p role="alert">Đã đến hạn theo đồng hồ trình duyệt. Không tự gia hạn.</p>}
      {!closed && !expired && !rejected && !options.length && role === 'TECHNICIAN' &&
        <p role="status">{has('AUTHORIZATION') && !has('POST_SIMULATOR') ? 'Chờ biên nhận trả pin. Cấp phép chưa chứng minh bàn giao.' : 'Chờ bằng chứng hợp lệ từ các bên.'}</p>}
      {busy || attempt?.state === 'pending' ? <p role="status">Đang gửi quyết định…</p> :
        attempt?.state === 'uncertain' ? <div className="message"><p>Kết quả chưa rõ. Chỉ gửi lại nguyên yêu cầu với cùng mã.</p>
          <button disabled={read.loading} onClick={() => void submit()}>Gửi lại đúng yêu cầu trước</button></div> :
        <>{options.some(d => d.endpoint === 'settle') &&
          <label>Ghi chú chốt bù trừ<input value={note} onChange={e => setNote(e.target.value)} required/></label>}
          <div className="customer-actions">{options.map(d => <button key={stage + d.label}
            className={d.body.confirm === false ? '' : 'primary'}
            disabled={read.loading || (d.endpoint === 'settle' && !note.trim())}
            onClick={() => void submit(d)}>{d.label}</button>)}</div></>}
      {projection && <details><summary>Mã đối chiếu</summary><p>Thao tác {projection.operation_id}</p><p>Biên nhận {projection.receipt_id ?? 'Đang chờ'}</p></details>}
      {view.operation_id && <><p>Thao tác <code>{view.operation_id}</code><br/>
        {view.returning ? 'Trả lại pin cũ' : 'Kiểm tra quyền giữ pin'} · Hạn {new Date(view.expires_at!).toLocaleTimeString('vi-VN')}</p>
        <ul aria-label="Nguồn bằng chứng">{proofs.map(p => <li key={p.id}>{p.source_kind.startsWith('POST_') ? 'POST · ' :
          view.returning && ['SIMULATOR','TECHNICIAN','CUSTOMER'].includes(p.source_kind) ? 'PRE · ' : ''}
          {sources[p.source_kind.replace(/^POST_/, '')] ?? p.source_kind}
          {p.confirmed === false ? ' · Từ chối' : p.confirmed === true ? ' · Xác nhận' : ''}
          {' · '}{new Date(p.observed_at).toLocaleTimeString('vi-VN')}</li>)}</ul>
        <details><summary>Phiên bản và mã bằng chứng</summary><p>Phiên v{view.swap_version} · Hoàn tiền v{view.refund_version}</p>
          {proofs.map(p => <p key={p.id}>{p.source_kind} · {p.id}<br/>{p.payload_hash}</p>)}</details></>}
    </>}
  </section>;
}
