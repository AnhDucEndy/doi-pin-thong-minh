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

const icons: Record<View,string> = {
  dashboard: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  transactions: 'M3 7h18l-5-5 M21 17H3l5 5',
  alerts: 'M12 3 2 21h20z M12 10v4 M12 17v.2',
  stations: 'M4 3h16v18H4z M12 3v18 M4 12h16 M8 7v1 M16 16v1',
  reservations: 'M3 3h6v6H3z M15 3h6v6h-6z M3 15h6v6H3z M15 15h2v2h4v4 M15 21h1',
  batteries: 'M3 6h16v12H3z M22 10v4 M11 9l-2 3h4l-2 3',
  devices: 'M3 9q9-9 18 0 M6 13q6-6 12 0 M9 17q3-3 6 0 M12 20v.1',
  accounts: 'M5 21v-2a7 6 0 0 1 14 0v2 M8 7a4 4 0 1 1 8 0 4 4 0 1 1-8 0',
  recovery: 'M3 4v6h6 M3 10a9 9 0 1 1 2 8 M12 7v6l3 2',
};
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

  return <div className={user?.role === 'ADMIN' ? 'app-shell admin-mode' : user?.role === 'TECHNICIAN' ? 'app-shell admin-mode tech-mode' : user ? 'app-shell customer-mode' : 'app-shell sign-in'}>
    <a className="skip-link" href="#main-content">Đến nội dung chính</a>
    <header><a href="/" className="brand"><span className="brand-icon" aria-hidden="true"><svg width="26" height="31" viewBox="0 0 26 31"><path fill="currentColor" d="M15 1 2 18h9l-1 12 14-18h-10z"/></svg></span><span>ĐỔI PIN<span className="brand-sub">MẠNG LƯỚI THÔNG MINH</span></span></a><span className="environment"><i/> Môi trường mô phỏng</span></header>
    <main id="main-content" tabIndex={-1}>
      {user && <h1 className="sr-title">Đổi pin · {navigation.find(item => item.id === view)?.label}</h1>}
      {error && <div className="message error" role="alert">{error}</div>}
      {notice && <div className="message success" role="status">{notice}</div>}
      {!user ? <div className="login-layout"><section className="card login-card"><span className="eyebrow">CHÀO MỪNG TRỞ LẠI</span><h1>Đăng nhập</h1><p>Truy cập không gian đổi pin của bạn.</p><form onSubmit={signIn}><label>Tên tài khoản<input name="username" autoComplete="username" required maxLength={100} autoFocus/></label><label>Mật khẩu<input name="password" type="password" autoComplete="current-password" required maxLength={256}/></label><button className="primary" disabled={busy}>{busy ? 'Đang xác thực…' : 'Đăng nhập →'}</button></form><p className="hint">Sử dụng tài khoản đã được quản trị viên cấp.</p></section><aside>
          <svg className="locker-art" aria-hidden="true" viewBox="0 0 420 210">
            <path d="M0 184H420M0 192H420M0 200H420" stroke="#548477" opacity=".4"/>
            <path d="M50 182V90H130M390 182V53H269" fill="none" stroke="#8ba99a" strokeDasharray="3 6"/>
            <g fill="#c6f266"><circle cx="50" cy="90" r="5"/><circle cx="390" cy="53" r="5"/></g>
            <path d="M120 36l34-20h140l-34 20z" fill="#dfffb1"/><path d="M260 36l34-20v148l-34 20" fill="#67af81"/>
            <rect x="120" y="36" width="140" height="148" rx="5" fill="#bcf16e"/>
            {Array.from({length:6},(_,i)=><g key={i} transform={`translate(${128+i%2*64} ${46+Math.floor(i/2)*44})`}>
              <rect width="60" height="40" rx="4" fill="#153f37"/><rect x="10" y="12" width="29" height="16" rx="3" fill="#6f9882"/>
              <path d="M16 17v6m6-6v6m6-6v6" stroke="#d9fbaa" strokeWidth="3"/>
              <circle cx="51" cy="20" r="2" fill="#bcf16e"/></g>)}
          </svg>
          <h2>Một tài khoản.<br/>Kết nối cả mạng lưới.</h2><p>Tìm trạm, theo dõi giao dịch và vận hành tủ đổi pin theo quyền của bạn.</p><div className="role-tags">{Object.values(roles).map(role => <span key={role}>{role}</span>)}</div></aside></div> : <>
        <section className="card profile"><div><h2>{roles[user.role]}</h2><p><span className="badge">{states[user.state]}</span> <span className="hint">@{user.username}</span></p></div><button disabled={busy} onClick={signOut}>Đăng xuất</button></section>
        <div className={user.role !== 'CUSTOMER' ? 'admin-frame' : undefined}>
        <nav className={user.role !== 'CUSTOMER' ? 'module-nav admin-sidebar' : 'module-nav'} aria-label="Chức năng theo vai trò">{navigation.map(module => <button key={module.id} aria-current={view === module.id ? 'page' : undefined} onClick={() => { setView(module.id); setError(''); setNotice(''); }}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[module.id]}/></svg>{module.label}</button>)}</nav>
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
