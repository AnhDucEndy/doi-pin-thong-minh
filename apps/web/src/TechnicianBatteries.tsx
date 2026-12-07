import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './api';
import type { Api } from './api';
import type { Battery } from './adminModel';
import { allPages } from './adminModel';
import { dateTime } from './customerModel';
import { Feedback, useNow, useResource } from './CustomerUI';
import { ActionFeedback, AdminHeading as Heading, useAdminAction as useAction } from './AdminUI';
import { batteryActionBody, freshnessLabels, telemetryFreshness, uuidPattern } from './technicianModel';
import type { Reading, Telemetry } from './technicianModel';

export function TechnicianBatteries({ api }: { api: Api }) {
  const [selected, setSelected] = useState(''), [denial, setDenial] = useState('');
  const load = useCallback(() => allPages<Battery>(api, '/v1/batteries'), [api]); const pins = useResource('tech-batteries', load, 3000);
  const denied = useCallback(() => { setSelected(''); setDenial('Backend đã từ chối truy cập pin này. Detail và dữ liệu BMS cũ đã được ẩn.'); pins.refresh(); }, [pins.refresh]);
  const pin = pins.data?.find(pin => pin.id === selected);
  return <section className="admin-space"><Heading eyebrow="PIN TRONG PHẠM VI PHÂN CÔNG" title="Giám sát pin và BMS" description="Danh sách pin do Backend giới hạn theo ngăn thuộc trạm được giao. Vị trí và người giữ chỉ đọc." refresh={pins.refresh}/><Feedback loading={pins.loading} error={pins.error || denial} retry={() => { setDenial(''); pins.refresh(); }} empty={!pins.data?.length && 'Chưa có pin trong phạm vi kỹ thuật.'}/>
    {!pins.error && <><div className="card table-scroll" tabIndex={0} role="region" aria-label="Bảng pin kỹ thuật"><table><thead><tr><th>Pin</th><th>Vòng đời</th><th>Vị trí chỉ đọc</th><th>Chi tiết</th></tr></thead><tbody>{pins.data?.map(row => <tr key={row.id}><td><strong>{row.serial}</strong><small className="row-meta">{row.family}</small></td><td><span className="badge">{row.lifecycle}</span></td><td>{row.location_kind}<small className="row-meta">{row.compartment_id ?? row.holder_user_id ?? 'Chưa xác định'}</small></td><td><button onClick={() => { setSelected(row.id); setDenial(''); }}>Kiểm tra BMS {row.serial}</button></td></tr>)}</tbody></table></div>
    {pin && <BatteryDetail key={pin.id} api={api} pin={pin} disabled={pins.loading} onChanged={pins.refresh} onDenied={denied}/>}</>}
  </section>;
}
function BatteryDetail({ api, pin, disabled, onChanged, onDenied }: { api: Api; pin: Battery; disabled: boolean; onChanged: () => void; onDenied: () => void }) {
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const now = useNow(); const [cursorStack, setCursorStack] = useState<(string | null)[]>([null]); const cursor = cursorStack[cursorStack.length - 1];
  const read = useCallback(async (path: string) => {
    try { return await api<Telemetry>(path); } catch (error) { if (alive.current && error instanceof ApiError && [403, 404].includes(error.status)) onDenied(); throw error; }
  }, [api, onDenied]);
  const loadLatest = useCallback(() => read(`/v1/batteries/${pin.id}/telemetry?limit=1`), [read, pin.id]);
  const latest = useResource('latest-bms:' + pin.id, loadLatest, 3000);
  const loadHistory = useCallback(() => read(`/v1/batteries/${pin.id}/telemetry?limit=20` + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')), [read, pin.id, cursor]);
  const history = useResource('history-bms:' + pin.id + ':' + cursor, loadHistory);
  const status = telemetryFreshness(latest.data?.items[0], latest.data?.assessment, now);
  const assessment = latest.data?.assessment;
  return <section className="card" aria-label="Chi tiết pin kỹ thuật"><Heading eyebrow="BMS & BẰNG CHỨNG" title={pin.serial} refresh={() => { latest.refresh(); history.refresh(); onChanged(); }}/>
    <dl className="detail-grid"><div><dt>Vòng đời / phiên bản</dt><dd>{pin.lifecycle} · v{pin.version}</dd></div><div><dt>Vị trí và người giữ (chỉ đọc)</dt><dd>{pin.location_kind} · Ngăn: {pin.compartment_id ?? '—'} · Khách giữ: {pin.holder_user_id ?? '—'}</dd></div></dl>
    <Feedback loading={latest.loading} error={latest.error} retry={latest.refresh}/>
    <div className={'bms-assessment ' + (status === 'fresh' ? '' : 'attention')} role="status"><strong>{freshnessLabels[status]}</strong><p>{status === 'fresh' && assessment ? `Backend đánh giá khả dụng: ${assessment.available ? 'Có' : 'Không'} tại ${dateTime(assessment.at)}.` : 'Chưa có đánh giá còn mới để hiển thị khả dụng hiện tại.'}</p><p>Độ mới không phải chứng nhận an toàn hoặc quyền khôi phục. Một mẫu BMS, heartbeat hay ACK đều không đủ thay cho SNAPSHOT và kiểm tra hệ thống.</p>
      {assessment && <p className="hint">Policy từ server: SOC ≥ {assessment.limits[0] ?? '—'}%; SOH ≥ {assessment.limits[1] ?? '—'}%; T ≤ {assessment.limits[2] ?? '—'}°C; TTL {assessment.limits[3] ?? '—'} giây. Ngưỡng mô phỏng, không phải tiêu chuẩn vận hành thực.</p>}</div>
    {latest.data?.items[0] && <ReadingTable rows={latest.data.items} label="Mẫu BMS mới nhất"/>}
    <h3>Lịch sử BMS</h3><Feedback loading={history.loading} error={history.error} retry={history.refresh} empty={!history.data?.items.length && 'Chưa có mẫu telemetry trong trang này.'}/>
    {history.data && <><BmsPlot rows={history.data.items}/><ReadingTable rows={history.data.items} label="Lịch sử BMS"/></>}
    <div className="pagination"><button disabled={cursorStack.length === 1 || history.loading} onClick={() => setCursorStack(previous => previous.slice(0, -1))}>Mẫu mới hơn</button><span>Trang {cursorStack.length} · tối đa20 mẫu</span><button disabled={!history.data?.next_cursor || history.loading || !!history.error} onClick={() => setCursorStack(previous => [...previous, history.data!.next_cursor])}>Mẫu cũ hơn</button></div>
    <p className="hint">Lịch sử theo received_at/cursor của API; trang cũ không được dùng thay mẫu mới nhất hoặc assessment hiện tại.</p>
    <BatteryEvidence key={pin.id + ':' + pin.version} api={api} pin={pin} disabled={disabled || latest.loading || !!latest.error || !!history.error} onChanged={() => { latest.refresh(); history.refresh(); onChanged(); }}/>
  </section>;
}
function ReadingTable({ rows, label }: { rows: Reading[]; label: string }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={label}><table><thead><tr><th>SOC %</th><th>SOH %</th><th>T °C</th><th>Lỗi / chất lượng</th><th>Đo lúc</th><th>Nhận lúc</th></tr></thead><tbody>{rows.map(row => <tr key={row.id}><td>{row.soc ?? 'Thiếu'}</td><td>{row.soh ?? 'Thiếu'}</td><td>{row.temperature_c ?? 'Thiếu'}</td><td>{row.fault_codes.join(', ') || 'Không có cờ lỗi'}<small className="row-meta">{row.quality_ok ? 'Chất lượng hợp lệ' : 'Chất lượng chưa xác minh'}</small></td><td>{dateTime(row.measured_at)}</td><td>{dateTime(row.received_at)}</td></tr>)}</tbody></table></div>;
}
function BatteryEvidence({ api, pin, disabled, onChanged }: { api: Api; pin: Battery; disabled: boolean; onChanged: () => void }) {
  const action = useAction(api); const [kind, setKind] = useState(pin.lifecycle === 'REGISTERED' ? 'ACTIVATE' : pin.lifecycle === 'IN_SERVICE' ? 'QUARANTINE' : 'RESTORE'); const [error, setError] = useState('');
  const options = pin.lifecycle === 'REGISTERED' ? ['ACTIVATE', 'QUARANTINE'] : pin.lifecycle === 'IN_SERVICE' ? ['QUARANTINE'] : pin.lifecycle === 'QUARANTINED' ? ['RESTORE'] : [];
  return <section className="evidence-panel" aria-label="Bằng chứng xử lý pin"><h3>Xử lý pin theo bằng chứng</h3><ActionFeedback api={api} action={action}/><Feedback error={error}/>{!!options.length && <form onSubmit={event => {
    event.preventDefault(); const form = new FormData(event.currentTarget); let body;
    try { body = batteryActionBody(pin.version, kind, String(form.get('reason')), String(form.get('evidence') ?? ''), String(form.get('alerts') ?? '')); setError(''); } catch (error) { setError((error as Error).message); return; }
    if (!confirm('Gửi yêu cầu kiểm tra pin với bằng chứng đã nhập? Backend xác minh quyền, freshness, custody, holds và cảnh báo trước khi thay trạng thái.')) return;
    void action.run('battery:' + pin.id, `/v1/batteries/${pin.id}/actions`, 'POST', body).then(result => { if (result) onChanged(); });
  }}><label>Thao tác pin<select value={kind} onChange={event => setKind(event.target.value)}>{options.map(value => <option key={value} value={value}>{({ ACTIVATE: 'Xác minh đưa vào phục vụ', QUARANTINE: 'Cách ly pin', RESTORE: 'Khôi phục có bằng chứng' } as Record<string, string>)[value]}</option>)}</select></label><label>Lý do kiểm tra pin<input name="reason" required/></label>
    {kind !== 'QUARANTINE' && <label>ID SNAPSHOT pin<input name="evidence" pattern={uuidPattern} required placeholder="UUID sự kiện SNAPSHOT"/></label>}
    {kind === 'RESTORE' && <label>ID cảnh báo pin cần resolve cùng RESTORE<input name="alerts" placeholder="UUID cách nhau dấu phẩy; để trống nếu không yêu cầu"/><small>Chỉ nhập các cảnh báo riêng của pin đã kiểm tra. Backend quyết định tập nào được resolve nguyên tử; cảnh báo trạm/ngăn vẫn có thể chặn.</small></label>}
    <button className="primary" disabled={disabled || action.busy || action.blocked('battery:' + pin.id)}>Gửi yêu cầu xử lý pin</button>
  </form>}</section>;
}
function BmsPlot({ rows }: { rows: Reading[] }) {
  const [metric, setMetric] = useState<'soc' | 'soh' | 'temperature_c'>('soc');
  const selector = <label>Đại lượng biểu đồ<select value={metric} onChange={event => setMetric(event.target.value as typeof metric)}><option value="soc">SOC (%)</option><option value="soh">SOH (%)</option><option value="temperature_c">Nhiệt độ (°C)</option></select></label>;
  const points = rows.filter(row => row[metric] != null && Number.isFinite(row[metric]) && Number.isFinite(Date.parse(row.received_at)));
  if (points.length < 2) return <div className="bms-plot">{selector}<p className="hint">Cần ít nhất hai mẫu có thời điểm và giá trị hợp lệ trên trang để vẽ đại lượng này. Có thể chọn đại lượng khác; không điền dữ liệu thiếu.</p></div>;
  const times = points.map(row => Date.parse(row.received_at)), values = points.map(row => row[metric]!);
  const minT = Math.min(...times), spanT = Math.max(...times) - minT || 1, minV = Math.min(...values), maxV = Math.max(...values), spanV = maxV - minV || 1;
  return <div className="bms-plot">{selector}
    <svg viewBox="0 0 480 180" role="img" aria-label="Biểu đồ mẫu BMS trên trang lịch sử"><path d="M45 15V145H465" fill="none" stroke="#a4b5a1"/><text className="chart-unit" x="5" y="12">{metric === 'temperature_c' ? '°C' : '%'}</text><text x="5" y="25">{maxV}</text><text x="5" y="145">{minV}</text>{points.map((row, index) => <circle key={row.id} cx={45 + (times[index] - minT) / spanT * 410} cy={140 - (values[index] - minV) / spanV * 115} r="4" fill="#39715c"><title>{dateTime(row.received_at)} · {values[index]}{metric === 'temperature_c' ? '°C' : '%'}</title></circle>)}<text x="45" y="170">{new Date(minT).toLocaleTimeString('vi-VN')}</text><text x="390" y="170">{new Date(minT + spanT).toLocaleTimeString('vi-VN')}</text></svg>
    <p className="chart-caption">Thời điểm nhận (giờ địa phương): {dateTime(new Date(minT).toISOString())} – {dateTime(new Date(minT + spanT).toISOString())}</p>
    <p className="hint">Chỉ các mẫu thực trên trang, theo thời điểm nhận; không nội suy trường thiếu và không suy an toàn từ biểu đồ.</p>
  </div>;
}
