import type { Role } from './api';

export type View = 'dashboard' | 'transactions' | 'alerts' | 'stations' | 'accounts' | 'batteries' | 'devices' | 'reservations' | 'recovery';
const modules: { id: View; label: string; roles: readonly Role[] }[] = [
  { id: 'dashboard', label: 'Tổng quan vận hành', roles: ['ADMIN', 'TECHNICIAN'] },
  { id: 'transactions', label: 'Giao dịch và khoản thu', roles: ['ADMIN'] },
  { id: 'alerts', label: 'Cảnh báo', roles: ['ADMIN', 'TECHNICIAN'] },
  { id: 'stations', label: 'Trạm và ngăn tủ', roles: ['CUSTOMER', 'ADMIN', 'TECHNICIAN'] },
  { id: 'reservations', label: 'QR/RFID và giữ tài nguyên', roles: ['CUSTOMER', 'ADMIN'] },
  { id: 'batteries', label: 'Pin và BMS', roles: ['ADMIN', 'TECHNICIAN'] },
  { id: 'devices', label: 'Thiết bị và IoT', roles: ['ADMIN', 'TECHNICIAN'] },
  { id: 'accounts', label: 'Tài khoản', roles: ['ADMIN'] },
  { id: 'recovery', label: 'Recovery', roles: ['CUSTOMER', 'ADMIN', 'TECHNICIAN'] },
];
export const navigationFor = (role: Role) => modules.filter(module => module.roles.includes(role));
