import { useCallback, useEffect, useRef, useState } from 'react';
import { Compensation } from './Compensation';
import { NoDelivery } from './NoDelivery';
import QRCode from 'qrcode';
import type { Api, Page } from './api';
import { customerMutations } from './customerMutations';
import { Feedback, useNow, useResource } from './CustomerUI';
import { dateTime, isClosed, money, remaining, stationLabels, swapLabels, swapsPath } from './customerModel';
import type { QrChallenge, StationAvailability, Swap } from './customerModel';
import { Payment } from './Payment';
import { SwapProgress } from './SwapProgress';

export function CustomerSwaps({ api, owner, initialStation = '' }: { owner: string; api: Api; initialStation?: string }) {
  const [tab, setTab] = useState<'active' | 'history'>('active');
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [selected, setSelected] = useState('');
  const cursor = cursors[cursors.length - 1];
  const load = useCallback(() => api<Page<Swap>>(swapsPath(tab === 'active', cursor)), [api, tab, cursor]);
  const list = useResource('swaps:' + tab + ':' + cursor, load, tab === 'active' ? 3000 : 0);
  const activeLoad = useCallback(() => api<Page<Swap>>(swapsPath(true, null, 1)), [api]);
  const active = useResource('qr-active-guard', activeLoad, 3000);
  useEffect(() => { if (!selected && tab === 'active' && list.data?.items[0]) setSelected(list.data.items[0].id); }, [list.data, selected, tab]);
  const refresh = () => { list.refresh(); active.refresh(); };
  return <section className="customer-space" aria-label="Đổi pin và lịch sử">
    <div className="section-heading"><div><span className="eyebrow">HÀNH TRÌNH ĐỔI PIN</span><h2>Phiên đổi pin của bạn</h2></div><button onClick={refresh}>Làm mới danh sách</button></div>
    <p>Thực hiện tại trạm mô phỏng. Xác thực → giữ pin → chấp thuận phí → trả pin cũ → nhận pin mới.</p>
    <div className="customer-tabs" role="group" aria-label="Danh sách giao dịch"><button aria-pressed={tab === 'active'} onClick={() => { setTab('active'); setCursors([null]); setSelected(''); }}>Đang hoạt động</button><button aria-pressed={tab === 'history'} onClick={() => { setTab('history'); setCursors([null]); setSelected(''); }}>Lịch sử đổi pin</button></div>
    {tab === 'active' && <CustomerQr api={api} initialStation={initialStation} hasActive={!!active.data?.items.length} checking={active.loading || !!active.error || !active.data} guardError={active.error} onRefresh={active.refresh}/>}
    <div className="customer-swap-layout"><section aria-label={tab === 'active' ? 'Phiên đang hoạt động' : 'Lịch sử giao dịch'}>
      <Feedback loading={list.loading} error={list.error} retry={list.refresh} empty={!list.data?.items.length && (tab === 'active' ? 'Bạn chưa có phiên đang hoạt động. Đến trạm để xác thực bằng QR hoặc RFID.' : 'Chưa có giao dịch đã kết thúc trong trang này.')}/>
      <div className="swap-list">{list.data?.items.map(swap => <button className={'swap-list-item ' + (selected === swap.id ? 'selected' : '')} key={swap.id} onClick={() => setSelected(swap.id)} aria-pressed={selected === swap.id}>
        <span className="badge">{swapLabels[swap.state] ?? swap.state}</span><strong>{money(swap.amount_minor, swap.currency)}</strong><span>{dateTime(swap.created_at)}</span><small>Phiên · {swap.id.slice(0,8)}</small><span>Xem chi tiết →</span>
      </button>)}</div>
      <div className="pagination"><button disabled={cursors.length === 1 || list.loading} onClick={() => { setCursors(previous => previous.slice(0, -1)); setSelected(''); }}>Trang trước</button><span>Trang {cursors.length}</span><button disabled={!list.data?.next_cursor || list.loading || !!list.error} onClick={() => { setCursors(previous => [...previous, list.data!.next_cursor]); setSelected(''); }}>Trang tiếp</button></div>
      <p className="hint">Theo thứ tự API cung cấp; không sắp xếp lại theo ngày. Mỗi trang tối đa 10 phiên.</p>
    </section>{selected ? <CustomerSwapDetail owner={owner} key={selected} api={api} id={selected} onChanged={refresh}/> : <aside className="card empty-state"><p>Chọn một phiên để xem chi tiết, khoản thu và tiến trình.</p></aside>}</div>
  </section>;
}

function CustomerQr({ api, initialStation, hasActive, checking, guardError, onRefresh }: { api: Api; initialStation: string; hasActive: boolean; checking: boolean; guardError: string; onRefresh: () => void }) {
  const journal = customerMutations(api);
  const [qr, setQr] = useState<QrChallenge | null>(() => journal.attempts.get('qr')?.result as QrChallenge ?? null);
  const [station, setStation] = useState(initialStation);
  const [image, setImage] = useState(''); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const alive = useRef(true); const now = useNow();
  const activeRef = useRef(hasActive); activeRef.current = hasActive;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { if (hasActive) { setQr(null); journal.attempts.delete('qr'); } }, [hasActive, journal]);
  const load = useCallback(async () => {
    let cursor: string | null = null; const items: StationAvailability[] = [];
    do { const page: Page<StationAvailability> = await api('/v1/stations?limit=100' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')); items.push(...page.items); cursor = page.next_cursor; } while (cursor);
    return items;
  }, [api]);
  const stations = useResource('qr-stations', load);
  useEffect(() => { if (!station && stations.data?.[0]) setStation(stations.data[0].station_id); }, [stations.data, station]);
  const expires = remaining(qr?.expires_at, now);
  useEffect(() => {
    let stopped = false; setImage('');
    if (qr && !hasActive && expires !== 0) void QRCode.toDataURL(qr.qr_token, { width: 220, margin: 2 }).then(value => { if (!stopped) setImage(value); }).catch(() => { if (!stopped) setError('Không tạo được hình QR. Hãy tải lại trạng thái.'); });
    return () => { stopped = true; };
  }, [qr, hasActive, expires === 0]);
  const attempt = journal.attempts.get('qr');
  const blocked = attempt?.state === 'uncertain' || attempt?.state === 'pending';
  async function create() {
    if (busy || hasActive || checking || blocked || (qr && expires !== 0)) return;
    setBusy(true); setError('');
    // Only a known, expired QR may be replaced explicitly with a fresh request.
    if (qr && expires === 0) journal.attempts.delete('qr');
    try { const result = await journal.run<QrChallenge>('qr', '/v1/qr-challenges', { station_id: station }); if (activeRef.current) journal.attempts.delete('qr'); else if (alive.current) setQr(result); }
    catch (error) { if (alive.current) setError((error as Error).message); }
    finally { if (alive.current) setBusy(false); }
  }
  return <section className="card qr-panel" aria-label="Xác thực tại trạm"><div><span className="eyebrow">BƯỚC 01 · TẠI TRẠM</span><h3>Xác thực một lần bằng QR</h3><p>Chọn đúng trạm bạn đang đứng. Bộ đọc mô phỏng tại trạm xác thực mã; giao diện chỉ theo dõi kết quả.</p>
    <Feedback loading={stations.loading || checking} error={error || guardError || stations.error} retry={() => { stations.refresh(); onRefresh(); }} empty={!stations.data?.length && 'Chưa có trạm để cấp QR.'}/>
    {hasActive ? <p className="message">Bạn đã có phiên đang hoạt động. Tiếp tục phiên hiện tại bên dưới.</p> : <><label>Trạm xác thực<select value={station} onChange={event => setStation(event.target.value)} disabled={busy || (!!qr && expires !== 0)}>{stations.data?.map(s => <option value={s.station_id} key={s.station_id}>{s.name} · {stationLabels[s.operational_state] ?? s.operational_state}</option>)}</select></label><button className="primary" disabled={busy || checking || !station || !stations.data?.some(s => s.station_id === station) || !!stations.error || blocked || (!!qr && expires !== 0)} onClick={() => void create()}>{busy ? 'Đang cấp mã…' : qr && expires === 0 ? 'Cấp QR mới' : 'Cấp QR một lần'}</button></>}
    {blocked && <p role="status">Yêu cầu cấp QR chưa rõ kết quả. Không tự tạo mã khác; hãy kiểm tra trạng thái tại trạm.</p>}
    <p className="hint">Bạn cũng có thể dùng RFID đã được cấp tại bộ đọc của trạm.</p></div>
    {qr && !hasActive && <div className="qr-display">{expires === 0 ? <p role="status">QR đã hết hạn trên đồng hồ trình duyệt. Cấp mã mới; Backend xác nhận hiệu lực khi quét.</p> : <>{image && <img src={image} width="220" height="220" alt="QR xác thực một lần"/>}<p>Còn khoảng {expires} giây</p>
      {location.hostname === '127.0.0.1' && <>
        <button onClick={async () => {
          try { await navigator.clipboard.writeText(qr.qr_token); setError(''); }
          catch { setError('Không thể sao chép. Kiểm tra quyền clipboard của trình duyệt.'); }
        }}>Sao chép mã cho bộ đọc mô phỏng</button>
        <p className="hint">Chỉ dán vào bộ đọc tại trạm. Mã có thể lưu trong lịch sử clipboard.</p>
      </>}
      <p className="hint">Sau khi quét, phiên sẽ xuất hiện bên dưới.</p></>}</div>}
  </section>;
}

function CustomerSwapDetail({ api, id, owner, onChanged }: { owner: string; api: Api; id: string; onChanged: () => void }) {
  const load = useCallback(() => api<Swap>(`/v1/swaps/${id}`), [api, id]);
  const detail = useResource('detail:' + id, load, 1000);
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const alive = useRef(true); const journal = customerMutations(api); const now = useNow();
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const swap = detail.data; const expires = remaining(swap?.reservation_expires_at, now);
  useEffect(() => { setError(''); }, [swap?.state, swap?.version]);
  async function change(action: 'reserve' | 'cancel') {
    if (!swap || busy || detail.error || detail.loading) return;
    setBusy(true); setError('');
    try { await journal.run(action + ':' + id, `/v1/swaps/${id}/${action}`, { expected_version: swap.version, ...(action === 'cancel' ? { reason: 'Khách hủy trước thanh toán' } : {}) }); }
    catch (error) { if (alive.current) setError((error as Error).message); }
    finally { if (alive.current) { setBusy(false); detail.refresh(); onChanged(); } }
  }
  const reserveBlocked = journal.attempts.has('reserve:' + id); const cancelBlocked = journal.attempts.has('cancel:' + id);
  // A fresh server RESERVED state confirms reserve without replaying its POST.
  // Unconfirmed cancellation/consent still prevents another financial decision.
  const reserveUnconfirmed = reserveBlocked && journal.attempts.get('reserve:' + id)?.state !== 'done' && swap?.state === 'VERIFIED';
  return <section className="card swap-detail" aria-label="Chi tiết phiên đổi pin">
    <div className="section-heading"><h3>Chi tiết phiên</h3><button disabled={busy} onClick={detail.refresh}>Tải lại trạng thái phiên</button></div>
    <Feedback loading={detail.loading} error={detail.error || error} retry={detail.refresh}/>
    {swap && <><span className={'badge ' + (swap.state === 'REVIEW_REQUIRED' ? 'muted' : '')}>{swapLabels[swap.state] ?? swap.state}</span>
      <details className="swap-refs"><summary>Thông tin phiên · {swap.id.slice(0,8)}</summary><dl className="detail-grid"><div><dt>Mã phiên</dt><dd>{swap.id}</dd></div><div><dt>Trạm</dt><dd>{swap.station_id}</dd></div><div><dt>Tạo lúc</dt><dd>{dateTime(swap.created_at)}</dd></div><div><dt>Xác thực</dt><dd>{swap.verified_via}</dd></div><div><dt>Phí theo báo giá</dt><dd>{money(swap.amount_minor, swap.currency)}</dd></div><div><dt>Phiên bản dữ liệu</dt><dd>{swap.version}</dd></div></dl></details>
      {swap.state === 'REVIEW_REQUIRED' && <CopySwap id={swap.id}/>}
      {!detail.error && swap.compensation_confirmation && swap.customer_id === owner && <Compensation owner={owner} role="CUSTOMER" api={api} id={id} onChange={detail.refresh}/>}
      {!detail.error && !swap.compensation_confirmation && swap.recovery_confirmation?.protocol_version === '0.3' && swap.customer_id === owner &&
        <NoDelivery key={swap.recovery_confirmation.operation_id} view={swap} owner={owner} role="CUSTOMER" api={api} id={id} refresh={detail.refresh}/>}
      {swap.state === 'RESERVED' && <div className="message"><p>Hạn giữ pin: {dateTime(swap.reservation_expires_at)}</p><p>{expires === 0 ? 'Đã đến hạn trên đồng hồ trình duyệt. Chờ Backend xác nhận, không tự coi là đã hủy.' : expires == null ? 'Chưa có thời hạn hợp lệ. Hãy tải lại trạng thái.' : `Còn khoảng ${expires} giây để chấp thuận phí.`}</p></div>}
      <div className="customer-actions">{swap.state === 'VERIFIED' && <button className="primary" disabled={busy || detail.loading || !!detail.error || reserveBlocked || cancelBlocked} onClick={() => void change('reserve')}>Giữ pin và hai ngăn</button>}
      {['VERIFIED', 'RESERVED'].includes(swap.state) && <button disabled={busy || detail.loading || !!detail.error || reserveUnconfirmed || cancelBlocked || journal.attempts.has('consent:' + id)} onClick={() => { if (confirm('Hủy phiên trước thanh toán? Hệ thống sẽ kiểm tra trạng thái mới nhất.')) void change('cancel'); }}>Hủy trước thanh toán</button>}</div>
      {busy && <p role="status">Đang gửi yêu cầu. Không thao tác lặp.</p>}
      {(reserveUnconfirmed || cancelBlocked && !isClosed(swap.state)) && <p className="message" role="status">Kết quả thao tác chưa xác định. Chỉ tải lại trạng thái; không gửi lại yêu cầu.</p>}
      {(swap.state === 'RESERVED' || swap.consented_at) && <Payment api={api} role="CUSTOMER" swap={swap} disabled={busy || detail.loading || !!detail.error || cancelBlocked || reserveUnconfirmed} onChanged={() => { detail.refresh(); onChanged(); }}/>}<SwapProgress swap={swap}/>
      {swap.return_compartment_id && <details><summary>Mã ngăn tủ</summary><p>Ngăn trả pin: <code>{swap.return_compartment_id}</code></p>{swap.supply_compartment_id && <p>Ngăn nhận pin mới: <code>{swap.supply_compartment_id}</code></p>}</details>}
      {isClosed(swap.state) && <p className="hint">Kết thúc theo Backend lúc {dateTime(swap.closed_at)}. Giao diện không tự đổi vị trí pin hoặc giải phóng tài nguyên.</p>}
    </>}
  </section>;
}

function CopySwap({ id }: { id: string }) {
  const [notice,setNotice] = useState('');
  return <div className="copy-swap"><button onClick={async () => {
    try { await navigator.clipboard.writeText(id); setNotice('Đã sao chép. Gửi mã cho nhân viên hỗ trợ.'); }
    catch { setNotice('Mở thông tin phiên để sao chép mã thủ công.'); }
  }}>Sao chép mã phiên</button><small role="status">{notice}</small></div>;
}
