import { useCallback, useState } from 'react';
import type { Api, Page, User } from './api';
import type { View } from './navigation';
import { allPages, roleNames } from './adminModel';
import type { Alert, Dashboard, ReadState } from './adminModel';
import type { StationAvailability } from './customerModel';
import { dateTime } from './customerModel';
import { Feedback, useResource } from './CustomerUI';
import { ActionFeedback, AdminHeading, useAdminAction } from './AdminUI';
import { AdminAccounts } from './AdminAccounts';
import { AdminDevices, AdminStations } from './AdminAssets';
import { AdminBatteries } from './AdminBatteries';
import { AdminTransactions } from './AdminTransactions';

export function AdminWorkspace(props: { api: Api; user: User; view: View; navigate: (view: View) => void; onSelfChanged: () => void }) {
  return props.user.role === 'ADMIN' ? <AuthorizedAdmin {...props}/> : <p role="alert">Bạn không có quyền truy cập quản trị.</p>;
}
function AuthorizedAdmin({ api, user, view, navigate, onSelfChanged }: { api: Api; user: User; view: View; navigate: (view: View) => void; onSelfChanged: () => void }) {
  const loadUsers = useCallback(() => allPages<User>(api, '/v1/users'), [api]); const users = useResource('admin-users', loadUsers);
  const loadStations = useCallback(() => allPages<StationAvailability>(api, '/v1/stations'), [api]); const stations = useResource('admin-stations', loadStations);
  switch (view) {
    case 'dashboard': return <AdminDashboard api={api} navigate={navigate}/>;
    case 'accounts': return <AdminAccounts api={api} users={users} stations={stations} self={user} onSelfChanged={onSelfChanged}/>;
    case 'stations': return <AdminStations api={api} stations={stations}/>;
    case 'devices': return <AdminDevices api={api} stations={stations}/>;
    case 'batteries': return <AdminBatteries api={api}/>;
    case 'transactions': return <AdminTransactions api={api}/>;
    case 'alerts': return <AdminAlerts api={api} stations={stations}/>;
    case 'reservations': return <AdminCredentials api={api} users={users}/>;
    default: return <p role="alert">Chức năng không có trong phạm vi màn Admin này.</p>;
  }
}
function AdminDashboard({ api, navigate }: { api: Api; navigate: (view: View) => void }) {
  const load = useCallback(async () => {
    const result = await api<Dashboard>('/v1/dashboard');
    if (!['online_stations', 'offline_stations', 'open_alerts', 'review_swaps'].every(key => Number.isSafeInteger(result[key as keyof Dashboard]) && Number(result[key as keyof Dashboard]) >= 0) || typeof result.as_of !== 'string') throw new Error('Projection dashboard chưa hợp lệ. Không hiển thị số liệu thay thế.');
    return result;
  }, [api]);
  const dashboard = useResource('admin-dashboard', load, 3000);
  const metrics: { key: keyof Omit<Dashboard, 'as_of'>; label: string; view: View; text: string }[] = [
    { key: 'online_stations', label: 'Trạm online', view: 'stations', text: 'Kết nối theo đánh giá hệ thống' },
    { key: 'offline_stations', label: 'Trạm offline', view: 'devices', text: 'Kiểm tra kết nối thiết bị' },
    { key: 'open_alerts', label: 'Cảnh báo chưa đóng', view: 'alerts', text: 'Bao gồm đã đọc, chưa giải quyết' },
    { key: 'review_swaps', label: 'Phiên cần kiểm tra', view: 'transactions', text: 'Cần đối soát trước khi xử lý' },
  ];
  return <section className="admin-space"><AdminHeading eyebrow="ĐIỀU HÀNH MẠNG LƯỚI" title="Tổng quan vận hành" description="Theo dõi kết nối, cảnh báo và các phiên cần kiểm tra trong môi trường mô phỏng." refresh={dashboard.refresh}/><Feedback loading={dashboard.loading} error={dashboard.error} retry={dashboard.refresh}/>
    <div className="metric-grid">{metrics.map(metric => <button className="metric-card" data-attention={!!dashboard.data?.[metric.key] && metric.key !== "online_stations"} key={metric.key} onClick={() => navigate(metric.view)}><span>{metric.label}</span><strong>{dashboard.data ? dashboard.data[metric.key] : '—'}</strong><small>{metric.text}</small><span className="metric-link">Xem chi tiết →</span></button>)}</div>
    <p className="hint">Thời điểm đánh giá: {dateTime(dashboard.data?.as_of)}. Khi có lỗi, số liệu trước đó có thể đã cũ.</p>
    <div className="admin-two-columns"><section className="card"><span className="eyebrow">QUY TRÌNH QUẢN TRỊ</span><h3>Quyền đúng, dữ liệu rõ</h3><p>Admin quản lý tài khoản, cấu hình trạm và hồ sơ tài sản. Xử lý cảnh báo bằng chứng thuộc kỹ thuật viên theo phân công.</p><button onClick={() => navigate('accounts')}>Quản lý tài khoản và phân công →</button></section><section className="card"><span className="eyebrow">KHOẢN THU & GIAO NHẬN</span><h3>Đối soát theo phiên</h3><p>UNKNOWN cần xác minh cùng khoản thu. Không tự thu lại, mở cửa khác hoặc suy phiên hoàn tất từ Payment SUCCEEDED.</p><button onClick={() => navigate('transactions')}>Xem giao dịch và khoản thu →</button></section></div>
    <p className="message">Chọn một chỉ số để xem trạm, thiết bị, cảnh báo hoặc giao dịch liên quan.</p>
  </section>;
}
function AdminAlerts({ api, stations }: { api: Api; stations: ReadState<StationAvailability[]> }) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]); const cursor = cursors[cursors.length - 1];
  const load = useCallback(() => api<Page<Alert>>('/v1/alerts?limit=20' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')), [api, cursor]); const alerts = useResource('admin-alerts:' + cursor, load, 3000);
  return <section className="admin-space"><AdminHeading eyebrow="GIÁM SÁT CHỈ ĐỌC" title="Cảnh báo mạng lưới" description="Admin xem cảnh báo. Xác nhận đã đọc không phải đã giải quyết; ACK/resolve thuộc Technician đúng phạm vi." refresh={alerts.refresh}/><Feedback loading={alerts.loading} error={alerts.error} retry={alerts.refresh} empty={!alerts.data?.items.length && 'Không có cảnh báo trong trang này.'}/>
    <div className="card table-scroll" tabIndex={0} role="region" aria-label="Bảng cảnh báo"><table><thead><tr><th>Cảnh báo</th><th>Trạm / tài nguyên</th><th>Trạng thái</th><th>Số lần / phiên bản</th></tr></thead><tbody>{alerts.data?.items.map(alert => <tr key={alert.id}><td><strong>{alert.code}</strong><small className="row-meta">{alert.resolution_note ?? alert.id}</small></td><td>{stations.data?.find(station => station.station_id === alert.station_id)?.name ?? alert.station_id}<small className="row-meta">Ngăn: {alert.compartment_id ?? 'Toàn trạm'} · Pin: {alert.battery_id ?? '—'}</small></td><td><span className={'badge ' + (alert.state !== 'RESOLVED' ? 'muted' : '')}>{alert.state}</span></td><td>{alert.occurrences} lần · v{alert.version}</td></tr>)}</tbody></table></div>
    <div className="pagination"><button disabled={cursors.length === 1 || alerts.loading} onClick={() => setCursors(previous => previous.slice(0, -1))}>Trang trước</button><span>Trang {cursors.length}</span><button disabled={!alerts.data?.next_cursor || alerts.loading || !!alerts.error} onClick={() => setCursors(previous => [...previous, alerts.data!.next_cursor])}>Trang tiếp</button></div>
  </section>;
}
function AdminCredentials({ api, users }: { api: Api; users: ReadState<User[]> }) {
  const action = useAdminAction(api); const [created, setCreated] = useState<{ id: string; user_id: string; revoked: boolean } | null>(null);
  return <section className="admin-space"><AdminHeading eyebrow="ĐỊNH DANH TẠI TRẠM" title="Liên kết RFID mô phỏng" description="Chỉ quản lý định danh. Xác thực tại tủ thuộc bộ đọc thiết bị; không thao tác đổi pin thay Customer."/><ActionFeedback api={api} action={action}/><Feedback loading={users.loading} error={users.error} retry={users.refresh}/>
    <div className="admin-two-columns"><section className="card"><h3>Liên kết RFID</h3><form onSubmit={event => { event.preventDefault(); const element = event.currentTarget, form = new FormData(element), id = String(form.get('user')); void action.run<{ id: string; user_id: string; revoked: boolean }>('rfid-link:' + id, `/v1/users/${id}/credentials`, 'POST', { rfid_value: form.get('rfid') }).then(result => { element.querySelector<HTMLInputElement>('[name=rfid]')!.value = ''; if (result) setCreated(result); }); }}><label>Khách hàng<select name="user" required>{users.data?.filter(user => user.role === 'CUSTOMER' && user.state === 'ACTIVE').map(user => <option key={user.id} value={user.id}>{user.username} · {roleNames[user.role]}</option>)}</select></label><label>RFID mô phỏng<input type="password" name="rfid" autoComplete="off" maxLength={200} required/></label><button disabled={action.busy || users.loading || !!users.error || !users.data?.some(user => user.role === 'CUSTOMER' && user.state === 'ACTIVE')}>Liên kết RFID</button></form></section>
    <section className="card"><h3>Thu hồi RFID</h3><form onSubmit={event => { event.preventDefault(); const form = new FormData(event.currentTarget), id = String(form.get('credential')); if (!confirm('Thu hồi định danh RFID này?')) return; void action.run('rfid-revoke:' + id, `/v1/credentials/${id}/revoke`, 'POST', undefined).then(result => { if (result) setCreated(result as typeof created); }); }}><label>ID credential cần thu hồi<input name="credential" required/></label><button disabled={action.busy}>Thu hồi RFID</button></form><p className="hint">API hiện không có danh sách credential; nhập ID đã biết, không giả danh sách RFID hiện hành.</p></section></div>
    {created && <p className="message">Kết quả yêu cầu: credential {created.id} · {created.revoked ? 'Đã thu hồi' : 'Đã liên kết'}. Giá trị RFID không được hiển thị/lưu trong danh sách.</p>}
  </section>;
}
