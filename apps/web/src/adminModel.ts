import type { Api, Page } from './api';
export type ReadState<T> = { data: T | null; loading: boolean; error: string; refresh: () => void };
export type Station = { id: string; code: string; name: string; address: string; state: string; version: number };
export type Device = { id: string; station_id: string; serial: string; enabled: boolean; version: number; last_received_at: string | null; last_seq: number };
export type Slot = { id: string; slot_no: number; service_state: string; door_state: string; observed_present: boolean | null; observed_serial: string | null; version: number };
export type Battery = { id: string; serial: string; family: string; lifecycle: string; location_kind: string; compartment_id: string | null; holder_user_id: string | null; version: number };
export type Alert = { id: string; code: string; state: string; station_id: string; compartment_id: string | null; battery_id: string | null; occurrences: number; version: number; last_seen_at?: string; resolution_note?: string | null };
export type Dashboard = { online_stations: number; offline_stations: number; open_alerts: number; review_swaps: number; as_of: string };
export const roleNames = { ADMIN: 'Quản trị viên', CUSTOMER: 'Khách hàng', TECHNICIAN: 'Kỹ thuật viên' };
export const accountStates = { ACTIVE: 'Hoạt động', LOCKED: 'Đã khóa', INACTIVE: 'Ngừng sử dụng' };
export const operationalNames: Record<string, string> = { ACTIVE: 'Phục vụ', INACTIVE: 'Ngừng phục vụ', MAINTENANCE: 'Bảo trì', BLOCKED: 'Bị chặn', RETIRED: 'Ngừng vĩnh viễn', CLOSED: 'Đóng', OPEN: 'Mở', UNKNOWN: 'Chưa rõ' };
export async function allPages<T>(api: Api, path: string): Promise<T[]> {
  const items: T[] = []; let cursor: string | null = null;
  do { const page: Page<T> = await api(path + '?limit=100' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')); items.push(...page.items); cursor = page.next_cursor; } while (cursor);
  return items;
}
export function assignmentBody(ids: string[]) {
  if (new Set(ids).size !== ids.length) throw new Error('Danh sách trạm không được trùng.');
  return { station_ids: [...ids] }; // Full replacement. This DTO has no expected_version.
}
export function initialBatteryBody(form: FormData) {
  const location = String(form.get('location_kind'));
  return { serial: form.get('serial'), family: form.get('family'), location_kind: location,
    ...(location === 'COMPARTMENT' ? { compartment_id: form.get('compartment_id') } : {}),
    ...(location === 'CUSTOMER' ? { holder_user_id: form.get('holder_user_id') } : {}) };
}
