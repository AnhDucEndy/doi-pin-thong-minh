import { useState } from 'react';
import type { Api, Role, User } from './api';
import type { ReadState } from './adminModel';
import type { StationAvailability } from './customerModel';
import { accountStates, assignmentBody, roleNames } from './adminModel';
import { ActionFeedback, AdminHeading, useAdminAction } from './AdminUI';
import { Feedback } from './CustomerUI';

export function AdminAccounts({ api, users, stations, self, onSelfChanged }: { api: Api; users: ReadState<User[]>; stations: ReadState<StationAvailability[]>; self: User; onSelfChanged: () => void }) {
  const action = useAdminAction(api); const [selected, setSelected] = useState('');
  const target = users.data?.find(user => user.id === selected);
  async function change(user: User, changes: { role?: Role; state?: string }) {
    if (!confirm(`Cập nhật tài khoản ${user.username}? Các phiên truy cập hiện tại của tài khoản sẽ bị thu hồi.`)) return;
    const result = await action.run<User>('user:' + user.id, '/v1/users/' + user.id, 'PATCH', { expected_version: user.version, ...changes });
    if (result) { if (user.id === self.id) onSelfChanged(); else users.refresh(); }
  }
  return <section className="admin-space"><AdminHeading eyebrow="TRUY CẬP & PHÂN QUYỀN" title="Quản lý tài khoản" description="Quản lý riêng ba vai trò. Quyền và ràng buộc tài khoản được hệ thống kiểm tra ở mỗi yêu cầu." refresh={users.refresh}/>
    <ActionFeedback api={api} action={action}/><Feedback loading={users.loading} error={users.error} retry={users.refresh} empty={!users.data?.length && 'Chưa có tài khoản trong danh sách.'}/>
    <div className="card"><h3>Danh sách tài khoản</h3><div className="table-scroll" tabIndex={0} role="region" aria-label="Bảng tài khoản"><table><thead><tr><th>Tài khoản</th><th>Vai trò</th><th>Trạng thái</th><th>Thao tác</th></tr></thead><tbody>{users.data?.map(user => <tr key={user.id}><td><strong>{user.username}</strong><small className="row-meta">Phiên bản {user.version}{user.id === self.id ? ' · Bạn' : ''}</small></td><td><select aria-label={`Vai trò của ${user.username}`} value={user.role} disabled={action.busy || users.loading || !!users.error || action.blocked('user:' + user.id)} onChange={event => void change(user, { role: event.target.value as Role })}>{Object.entries(roleNames).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></td><td><span className={'badge ' + (user.state === 'ACTIVE' ? '' : 'muted')}>{accountStates[user.state]}</span></td><td><div className="inline-actions"><button disabled={action.busy || users.loading || !!users.error || action.blocked('user:' + user.id)} onClick={() => void change(user, { state: user.state === 'ACTIVE' ? 'LOCKED' : 'ACTIVE' })}>{user.state === 'ACTIVE' ? 'Khóa' : 'Mở khóa'}</button>{user.role === 'TECHNICIAN' && <button disabled={action.busy} onClick={() => setSelected(user.id)}>Phân công trạm cho {user.username}</button>}</div></td></tr>)}</tbody></table></div></div>
    <div className="admin-two-columns"><section className="card"><h3>Tạo tài khoản</h3><form onSubmit={event => { event.preventDefault(); const element = event.currentTarget, form = new FormData(element); void action.run<User>('create-user', '/v1/users', 'POST', { username: form.get('username'), password: form.get('password'), role: form.get('role') }).then(result => { element.querySelector<HTMLInputElement>('[name=password]')!.value = ''; if (result) { element.reset(); users.refresh(); } }); }}>
      <label>Tên tài khoản<input name="username" minLength={3} maxLength={100} required autoComplete="off"/></label><label>Mật khẩu ban đầu<input type="password" name="password" minLength={12} maxLength={256} required autoComplete="new-password"/></label><label>Vai trò mới<select name="role">{Object.entries(roleNames).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label><button className="primary" disabled={action.busy || action.blocked('create-user')}>Tạo tài khoản</button>
    </form></section><section className="card"><h3>Phân công kỹ thuật viên</h3><p>Chọn kỹ thuật viên trong danh sách để nhập một tập trạm thay thế hoàn chỉnh.</p><p className="message">Không có API đọc phân công hiện tại. Giao diện không hiển thị hoặc giả định danh sách hiện tại là rỗng.</p></section></div>
    {target?.role === 'TECHNICIAN' && <AssignmentForm key={target.id} api={api} target={target} stations={stations} disabled={users.loading || !!users.error} onSaved={users.refresh}/>}
  </section>;
}

function AssignmentForm({ api, target, stations, disabled, onSaved }: { api: Api; target: User; stations: ReadState<StationAvailability[]>; disabled: boolean; onSaved: () => void }) {
  const action = useAdminAction(api); const [ids, setIds] = useState<string[]>([]), [reviewed, setReviewed] = useState(false);
  return <section className="card assignment-panel" aria-label="Thay thế phân công trạm"><AdminHeading eyebrow="THAY THẾ TOÀN BỘ" title={`Phân công mới cho ${target.username}`}/>
    <p className="message error">Lưu sẽ THAY THẾ TOÀN BỘ danh sách trạm được giao. Các ô bên dưới chỉ là danh sách mới bạn soạn, không phải phân công hiện hành. Không chọn trạm nào nghĩa là thu hồi toàn bộ phân công.</p>
    <Feedback loading={stations.loading} error={stations.error} retry={stations.refresh}/><ActionFeedback api={api} action={action}/>
    <form onSubmit={event => { event.preventDefault(); if (!reviewed || disabled || stations.loading || stations.error) return; const chosen = stations.data?.filter(station => ids.includes(station.station_id)).map(station => station.name).join(', ') || 'KHÔNG CÓ TRẠM — thu hồi toàn bộ'; if (!confirm(`THAY THẾ TOÀN BỘ phân công của ${target.username} bằng: ${chosen}. Xác nhận ghi đè tập trạm hiện tại?`)) return; void action.run('user:' + target.id, `/v1/users/${target.id}/station-assignments`, 'PUT', assignmentBody(ids)).then(result => { if (result) { setReviewed(false); onSaved(); } }); }}>
      <fieldset disabled={action.busy || stations.loading || !!stations.error || disabled || action.blocked('user:' + target.id)}><legend>Danh sách thay thế mới</legend>{stations.data?.map(station => <label className="consent-check" key={station.station_id}><input type="checkbox" checked={ids.includes(station.station_id)} onChange={event => { setIds(previous => event.target.checked ? [...previous, station.station_id] : previous.filter(id => id !== station.station_id)); setReviewed(false); }}/><span>{station.name}</span></label>)}</fieldset>
      <p>Danh sách mới: {ids.length ? stations.data?.filter(station => ids.includes(station.station_id)).map(station => station.name).join(', ') : 'Chưa chọn trạm — nếu lưu sẽ thu hồi toàn bộ.'}</p>
      <label className="consent-check"><input type="checkbox" checked={reviewed} onChange={event => setReviewed(event.target.checked)}/><span>Tôi hiểu đây là thay thế toàn bộ, không phải thêm/bớt từng trạm; đã kiểm tra danh sách mới.</span></label>
      <button className="primary" disabled={!reviewed || disabled || action.busy || stations.loading || !!stations.error || action.blocked('user:' + target.id)}>Xác nhận thay thế toàn bộ phân công</button>
    </form>
  </section>;
}
