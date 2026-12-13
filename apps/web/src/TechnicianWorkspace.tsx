import { useCallback, useEffect, useState } from 'react';
import type { Api, Page, User } from './api';
import type { Alert, Dashboard, Device, ReadState } from './adminModel';
import type { View } from './navigation';
import { dateTime, stationLabels } from './customerModel';
import { Feedback, useResource } from './CustomerUI';
import { ActionFeedback, AdminHeading as Heading, useAdminAction as useAction } from './AdminUI';
import { scopedStations, uuidPattern } from './technicianModel';
import type { ScopedStation } from './technicianModel';
import { TechnicianStations } from './TechnicianStations';
import { TechnicianBatteries } from './TechnicianBatteries';

export function TechnicianWorkspace(props: { api: Api; user: User; view: View; navigate: (view: View) => void }) {
  return props.user.role === 'TECHNICIAN' ? <AuthorizedTechnician {...props}/> : <p role="alert">Bạn không có quyền truy cập không gian kỹ thuật.</p>;
}
function AuthorizedTechnician({ api, view, navigate }: { api: Api; view: View; navigate: (view: View) => void }) {
  const loadScope = useCallback(() => scopedStations(api), [api]); const scope = useResource('technician-scope', loadScope, 15_000);
  switch (view) {
    case 'dashboard': return <TechnicianDashboard api={api} scope={scope} navigate={navigate}/>;
    case 'stations': return <TechnicianStations api={api} scope={scope}/>;
    case 'batteries': return <TechnicianBatteries api={api}/>;
    case 'devices': return <TechnicianDevices api={api} scope={scope}/>;
    case 'alerts': return <TechnicianAlerts api={api} scope={scope}/>;
    default: return <p role="alert">Chức năng không thuộc phạm vi kỹ thuật.</p>;
  }
}
function TechnicianDashboard({ api, scope, navigate }: { api: Api; scope: ReadState<ScopedStation[]>; navigate: (view: View) => void }) {
  const load = useCallback(() => api<Dashboard>('/v1/dashboard'), [api]); const summary = useResource('tech-dashboard', load, 3000);
  return <section className="admin-space"><Heading eyebrow="GIÁM SÁT THEO PHÂN CÔNG" title="Tổng quan kỹ thuật" description="Số liệu do Backend giới hạn theo assignments của phiên. Không có quyền xem toàn bộ lịch sử khách hàng." refresh={() => { scope.refresh(); summary.refresh(); }}/>
    <Feedback loading={summary.loading} error={summary.error} retry={summary.refresh}/>
    <div className="metric-grid">{([['online_stations', 'Trạm online'], ['offline_stations', 'Trạm offline'], ['open_alerts', 'Cảnh báo chưa đóng'], ['review_swaps', 'Phiên cần kiểm tra']] as const).map(([key, label]) => <div className="metric-card" key={key}><span>{label}</span><strong>{Number.isSafeInteger(summary.data?.[key]) ? summary.data![key] : '—'}</strong><small>Theo projection Backend · {dateTime(summary.data?.as_of)}</small></div>)}</div>
    <Heading eyebrow="TRUY CẬP ĐÃ ĐƯỢC XÁC MINH" title="Trạm trong phạm vi kỹ thuật"/>
    <Feedback loading={scope.loading} error={scope.error} retry={scope.refresh} empty={!scope.data?.length && 'Chưa có trạm được phép truy cập trong lần kiểm tra này.'}/>
    {!scope.error && <div className="station-grid">{scope.data?.map(station => <article className="card" key={station.station_id}><span className="badge">{stationLabels[station.operational_state] ?? station.operational_state}</span><h3>{station.name}</h3><p>{station.address}</p><p>{station.available_count} pin khả dụng theo server</p><button onClick={() => navigate('stations')}>Kiểm tra trạm và ngăn →</button></article>)}</div>}
    <div className="admin-two-columns"><section className="card"><h3>Pin và evidence</h3><p>Theo dõi BMS, độ mới và custody chỉ đọc. Phục hồi cần bằng chứng mới cùng kiểm tra trạng thái server.</p><button onClick={() => navigate('batteries')}>Mở giám sát BMS →</button></section><section className="card"><h3>Tiếp nhận cảnh báo</h3><p>ACK chỉ ghi nhận đã đọc. Resolve có bằng chứng không tự khôi phục pin/ngăn hoặc giải phóng holds.</p><button onClick={() => navigate('alerts')}>Xem cảnh báo →</button></section></div>
  </section>;
}
function TechnicianDevices({ api, scope }: { api: Api; scope: ReadState<ScopedStation[]> }) {
  const [pollMs, setPollMs] = useState(3000);
  const load = useCallback(async () => {
    const items: Device[] = []; let cursor: string | null = null; let interval: number | undefined;
    do { const page: Page<Device> & { poll_interval_seconds?: number } = await api('/v1/devices?limit=100' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')); items.push(...page.items); cursor = page.next_cursor; interval = page.poll_interval_seconds ?? interval; } while (cursor);
    return { items, interval };
  }, [api]);
  const devices = useResource('tech-devices', load, pollMs);
  useEffect(() => { if (devices.data?.interval && Number.isFinite(devices.data.interval) && devices.data.interval > 0) setPollMs(devices.data.interval * 1000); }, [devices.data?.interval]);
  const visible = devices.data?.items.filter(device => scope.data?.some(station => station.station_id === device.station_id)) ?? [];
  return <section className="admin-space"><Heading eyebrow="KẾT NỐI TRẠM" title="Thiết bị trong phạm vi kỹ thuật" description="Trạng thái online/offline lấy từ projection server. Heartbeat không làm mới BMS và không chứng minh tác động cơ khí." refresh={() => { devices.refresh(); scope.refresh(); }}/><Feedback loading={devices.loading || scope.loading} error={devices.error || scope.error} retry={() => { devices.refresh(); scope.refresh(); }} empty={!visible.length && 'Chưa có thiết bị được phép hiển thị.'}/>
    {!scope.error && !devices.error && <div className="station-grid">{visible.map(device => { const station = scope.data!.find(station => station.station_id === device.station_id)!; return <article className="card" key={device.id}><span className={'badge ' + (station.operational_state === 'ONLINE' ? '' : 'muted')}>{stationLabels[station.operational_state]}</span><h3>{device.serial}</h3><p>{station.name}</p><p>{device.enabled ? 'Danh tính đang kích hoạt' : 'Danh tính đã vô hiệu hóa'}</p><p>Liên lạc được chấp nhận gần nhất: {device.last_received_at ? dateTime(device.last_received_at) : 'Chưa có heartbeat hợp lệ'}</p><p>Sequence: {device.last_seq}</p><p className="hint">Không suy BMS còn mới từ thời điểm liên lạc này.</p></article>; })}</div>}
  </section>;
}
function TechnicianAlerts({ api, scope }: { api: Api; scope: ReadState<ScopedStation[]> }) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]), [selected, setSelected] = useState(''); const cursor = cursors[cursors.length - 1];
  const load = useCallback(() => api<Page<Alert>>('/v1/alerts?limit=20' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')), [api, cursor]); const alerts = useResource('tech-alerts:' + cursor, load, 3000);
  const visible = alerts.data?.items.filter(alert => scope.data?.some(station => station.station_id === alert.station_id)) ?? [];
  const alert = visible.find(alert => alert.id === selected);
  return <section className="admin-space"><Heading eyebrow="CẢNH BÁO & BẰNG CHỨNG" title="Xử lý cảnh báo kỹ thuật" description="ACK và resolve là hai quyết định khác nhau. Không tự restore tài nguyên sau khi cảnh báo đóng." refresh={() => { alerts.refresh(); scope.refresh(); }}/><Feedback loading={alerts.loading || scope.loading} error={alerts.error || scope.error} retry={() => { alerts.refresh(); scope.refresh(); }} empty={!visible.length && 'Không có cảnh báo trong trang/phạm vi hiện tại.'}/>
    {!scope.error && !alerts.error && <><div className="card table-scroll" tabIndex={0} role="region" aria-label="Bảng cảnh báo kỹ thuật"><table><thead><tr><th>Cảnh báo</th><th>Trạm / tài nguyên</th><th>Trạng thái</th><th>Kiểm tra</th></tr></thead><tbody>{visible.map(row => <tr key={row.id}><td><strong>{row.code}</strong><small className="row-meta">{row.occurrences} lần · v{row.version}</small></td><td>{scope.data!.find(station => station.station_id === row.station_id)!.name}<small className="row-meta">Ngăn {row.compartment_id ?? 'Toàn trạm'} · Pin {row.battery_id ?? '—'}</small></td><td><span className="badge">{row.state}</span></td><td><button onClick={() => setSelected(row.id)}>Kiểm tra cảnh báo {row.code}</button></td></tr>)}</tbody></table></div>
    {alert && <AlertEvidence key={alert.id + ':' + alert.version} api={api} alert={alert} disabled={alerts.loading || scope.loading} onChanged={alerts.refresh}/>}</>}
    <div className="pagination"><button disabled={cursors.length === 1 || alerts.loading} onClick={() => { setCursors(previous => previous.slice(0, -1)); setSelected(''); }}>Trang trước</button><span>Trang {cursors.length}</span><button disabled={!alerts.data?.next_cursor || alerts.loading || !!alerts.error || !!scope.error} onClick={() => { setCursors(previous => [...previous, alerts.data!.next_cursor]); setSelected(''); }}>Trang tiếp</button></div>
  </section>;
}
function AlertEvidence({ api, alert, disabled, onChanged }: { api: Api; alert: Alert; disabled: boolean; onChanged: () => void }) {
  const action = useAction(api);
  return <section className="card evidence-panel" aria-label="Bằng chứng cảnh báo"><h3>{alert.code}</h3><p>Trạng thái: {alert.state} · phiên bản {alert.version}</p><ActionFeedback api={api} action={action}/>
    {alert.state === 'OPEN' && <button disabled={disabled || action.busy || action.blocked('alert:' + alert.id)} onClick={() => { if (!confirm('Chỉ xác nhận đã đọc cảnh báo, không resolve hoặc restore tài nguyên?')) return; void action.run('alert:' + alert.id, `/v1/alerts/${alert.id}/acknowledge`, 'POST', { expected_version: alert.version }).then(result => { if (result) onChanged(); }); }}>ACK · Xác nhận đã đọc</button>}
    {alert.state !== 'RESOLVED' && <form onSubmit={event => { event.preventDefault(); const form = new FormData(event.currentTarget); if (!confirm('Gửi SNAPSHOT và ghi nhận để Backend kiểm tra resolve? Không tự khôi phục pin/ngăn hoặc giao dịch.')) return; void action.run('alert:' + alert.id, `/v1/alerts/${alert.id}/resolve`, 'POST', { expected_version: alert.version, evidence_event_id: form.get('evidence'), resolution_note: form.get('note') }).then(result => { if (result) onChanged(); }); }}><label>ID SNAPSHOT cảnh báo<input name="evidence" pattern={uuidPattern} required/></label><label>Ghi nhận kiểm tra cảnh báo<input name="note" required/></label><button className="primary" disabled={disabled || action.busy || action.blocked('alert:' + alert.id)}>Gửi bằng chứng resolve cảnh báo</button></form>}
    <p className="hint">Cảnh báo COMMAND_TIMEOUT/mâu thuẫn command có thể cần quy trình đối soát riêng; Backend có thể từ chối resolve. Không mở cửa hoặc tự đổi recovery state.</p>
  </section>;
}
