import { StrictMode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import { Stations } from './Stations';
import { Batteries } from './Batteries';
import { Devices } from './Devices';
import { Reservations } from './Reservations';
import { Recovery } from './Recovery';
import { AdminWorkspace } from './AdminWorkspace';
import { TechnicianWorkspace } from './TechnicianWorkspace';

import { createApi } from './api';
import type { LoginResponse, Role, User } from './api';
import { navigationFor } from './navigation';
import type { View } from './navigation';
const roles: Record<Role, string> = { ADMIN: 'Quản trị viên', CUSTOMER: 'Khách hàng', TECHNICIAN: 'Kỹ thuật viên' };
const states = { ACTIVE: 'Hoạt động', LOCKED: 'Đã khóa', INACTIVE: 'Ngừng sử dụng' };

function App() {
  const [view, setView] = useState<View>('stations');
  const [customerStation, setCustomerStation] = useState('');
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const session = useRef(0);
  const clearSession = useCallback(() => {
    session.current += 1;
    setToken(null); setUser(null); setCustomerStation(''); setBusy(false); setView('stations'); setNotice('');
  }, []);
  const api = useMemo(() => {
    const generation = session.current;
    return createApi({ token, onUnauthorized: () => {
      if (session.current === generation) { clearSession(); setError('Phiên đã kết thúc. Vui lòng đăng nhập lại.'); }
    } });
  }, [token, clearSession]);
  const navigation = user ? navigationFor(user.role) : [];
  const allowed = navigation.some(module => module.id === view);
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setNotice(''); setBusy(true);
    const form = new FormData(event.currentTarget);
    try {
      const result = await api<LoginResponse>('/v1/auth/login', 'POST', { username: form.get('username'), password: form.get('password') });
      session.current += 1;
      setToken(result.access_token); setUser(result.user); setView(result.user.role !== 'CUSTOMER' ? 'dashboard' : 'stations');
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function signOut() {
    const generation = session.current;
    if (busy) return;
    setError(''); setBusy(true);
    try {
      await api('/v1/auth/logout', 'POST', undefined, crypto.randomUUID());
      if (generation !== session.current) return;
      clearSession(); setNotice('Bạn đã đăng xuất an toàn.');
    } catch (e) { if (generation === session.current) setError((e as Error).message); } finally { if (generation === session.current) setBusy(false); }
  }

  return <div className={user?.role === 'ADMIN' ? 'app-shell admin-mode' : user?.role === 'TECHNICIAN' ? 'app-shell admin-mode tech-mode' : 'app-shell'}>
    <a className="skip-link" href="#main-content">Đến nội dung chính</a>
    <header><a href="/" className="brand"><span className="brand-icon">ϟ</span><span>ĐỔI PIN<span className="brand-sub">MẠNG LƯỚI THÔNG MINH</span></span></a><span className="environment"><i/> Môi trường mô phỏng</span></header>
    <main id="main-content" tabIndex={-1}>
      <div className="intro"><span className="eyebrow">CỔNG THÔNG TIN</span><h1>{user ? `Xin chào, ${user.username}.` : 'Một tài khoản.\nKết nối cả mạng lưới.'}</h1><p>{user ? user.role === 'CUSTOMER' ? 'Tra cứu trạm và theo dõi đổi pin trong mạng lưới.' : user.role === 'TECHNICIAN' ? 'Theo dõi thiết bị và pin tại các trạm được phân công.' : 'Quản lý tài khoản, tài nguyên và hoạt động mạng lưới.' : 'Đăng nhập để truy cập không gian dành cho khách hàng, quản trị viên và kỹ thuật viên.'}</p></div>
      {error && <div className="message error" role="alert">{error}</div>}
      {notice && <div className="message success" role="status">{notice}</div>}
      {!user ? <div className="login-layout"><section className="card login-card"><span className="eyebrow">CHÀO MỪNG TRỞ LẠI</span><h2>Đăng nhập</h2><form onSubmit={signIn}><label>Tên tài khoản<input name="username" autoComplete="username" required maxLength={100} autoFocus/></label><label>Mật khẩu<input name="password" type="password" autoComplete="current-password" required maxLength={256}/></label><button className="primary" disabled={busy}>{busy ? 'Đang xác thực…' : 'Đăng nhập →'}</button></form><p className="hint">Sử dụng tài khoản đã được quản trị viên cấp.</p></section><aside><span className="large-bolt">ϟ</span><h2>Đúng người.<br/>Đúng quyền truy cập.</h2><p>Mỗi vai trò có một không gian riêng. Thông tin tài khoản được bảo vệ xuyên suốt phiên làm việc.</p><div className="role-tags">{Object.values(roles).map(role => <span key={role}>{role}</span>)}</div></aside></div> : <>
        <section className="card profile"><div><span className="eyebrow">PHIÊN CỦA BẠN</span><h2>{roles[user.role]}</h2><p><span className="badge">{states[user.state]}</span> <span className="hint">@{user.username}</span></p></div><button disabled={busy} onClick={signOut}>Đăng xuất</button></section>
        <div className={user.role !== 'CUSTOMER' ? 'admin-frame' : undefined}>
        <nav className={user.role !== 'CUSTOMER' ? 'module-nav admin-sidebar' : 'module-nav'} aria-label="Chức năng theo vai trò">{navigation.map(module => <button key={module.id} aria-current={view === module.id ? 'page' : undefined} onClick={() => { setView(module.id); setError(''); setNotice(''); }}>{module.label}</button>)}</nav>
        <div key={user.id + ':' + user.role} aria-label="Nội dung chức năng">
        {!allowed ? <section className="card" role="alert">Bạn không có quyền truy cập chức năng này.</section> : view === 'recovery' ? <Recovery key={user.id + ':' + user.role} api={api} owner={user.id} role={user.role}/> : user.role === 'ADMIN' ? <AdminWorkspace api={api} user={user} view={view} navigate={setView} onSelfChanged={() => { clearSession(); setNotice('Quyền tài khoản đã thay đổi. Vui lòng đăng nhập lại.'); }}/>
          : user.role === 'TECHNICIAN' ? <TechnicianWorkspace api={api} user={user} view={view} navigate={setView}/> : view === 'reservations' ? <Reservations owner={user.id} api={api} role={user.role} initialStation={customerStation}/> : view === 'stations' ? <Stations api={api} role={user.role} onStart={station => { setCustomerStation(station ?? ''); setView('reservations'); }}/>
          : view === 'batteries' ? <Batteries api={api} role={user.role}/> : view === 'devices' ? <Devices api={api} role={user.role}/> : <section className="card" role="alert">Bạn không có quyền truy cập chức năng này.</section>}
        </div>
        </div>
      </>}
    </main><footer><span>ĐỔI PIN · Hệ thống quản lý trạm</span><span>Dữ liệu và thiết bị mô phỏng</span></footer>
  </div>;
}

createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>);
