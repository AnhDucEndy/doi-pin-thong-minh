import { ApiError } from './api';
import type { Api, Page } from './api';
import { allPages } from './adminModel';
import type { Station } from './adminModel';
import type { StationAvailability } from './customerModel';
export type ScopedStation = StationAvailability & { detail: Station };
export type Reading = { id: string; soc: number | null; soh: number | null; temperature_c: number | null; fault_codes: string[]; quality_ok: boolean; measured_at: string; received_at: string };
export type Assessment = { available: boolean; at: string; limits: number[] };
export type Telemetry = Page<Reading> & { assessment?: Assessment };
export const uuidPattern = '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}';
export async function scopedStations(api: Api): Promise<ScopedStation[]> {
  const publicStations = await allPages<StationAvailability>(api, '/v1/stations');
  const results = await Promise.all(publicStations.map(async station => {
    try { const detail = await api<Station>('/v1/stations/' + station.station_id); return { ...station, detail }; }
    catch (error) { if (error instanceof ApiError && [403, 404].includes(error.status)) return null; throw error; }
  }));
  return results.filter((station): station is ScopedStation => station !== null);
}
export function telemetryFreshness(row: Reading | undefined, assessment: Assessment | undefined, now: number) {
  if (!row) return 'missing';
  const ttl = assessment?.limits[3];
  const received = Date.parse(row.received_at), assessed = Date.parse(assessment?.at ?? '');
  if (!ttl || !Number.isFinite(ttl) || ttl <= 0 || !Number.isFinite(received) || !Number.isFinite(assessed) || received > now || assessed > now) return 'unknown';
  if (now - received > ttl * 1000 || now - assessed > ttl * 1000) return 'stale';
  if (!row.quality_ok || [row.soc, row.soh, row.temperature_c].some(value => value == null || !Number.isFinite(value))) return 'unverified';
  return 'fresh'; // Temporal/quality display only, never a restoration permission.
}
export const freshnessLabels = { missing: 'Thiếu dữ liệu BMS', unknown: 'Chưa xác định độ mới', stale: 'Dữ liệu hoặc đánh giá đã cũ', unverified: 'Mẫu thiếu trường hoặc chưa xác minh chất lượng', fresh: 'Mẫu và đánh giá còn mới theo TTL server' };
export function batteryActionBody(version: number, action: string, reason: string, evidence: string, alerts: string) {
  if (!['ACTIVATE', 'QUARANTINE', 'RESTORE'].includes(action)) throw new Error('Thao tác không thuộc Technician.');
  if (!reason.trim()) throw new Error('Cần ghi rõ lý do kiểm tra.');
  if (action !== 'QUARANTINE' && !new RegExp('^' + uuidPattern + '$').test(evidence)) throw new Error('Cần ID SNAPSHOT dạng UUID hợp lệ.');
  const ids = alerts.split(',').map(value => value.trim()).filter(Boolean);
  if (action === 'RESTORE' && (new Set(ids).size !== ids.length || ids.some(id => !new RegExp('^' + uuidPattern + '$').test(id)))) throw new Error('ID cảnh báo phải là UUID, không trùng nhau.');
  return { expected_version: version, action, reason,
    ...(action !== 'QUARANTINE' ? { evidence_event_id: evidence } : {}),
    ...(action === 'RESTORE' ? { resolve_alert_ids: ids } : {}) };
}
