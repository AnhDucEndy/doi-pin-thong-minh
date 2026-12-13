import { useEffect, useRef, useState } from 'react';
import { ApiError } from './api';
import type { Api } from './api';
import { Feedback } from './CustomerUI';

// Keys and outcome only; passwords, RFID values, bodies and Device-Key are never retained.
export class AdminMutations {
  readonly attempts = new Map<string, { key: string; uncertain: boolean }>();
  constructor(private api: Api) {}
  async run<T>(operation: string, path: string, method: string, body: unknown): Promise<T> {
    if (this.attempts.has(operation)) throw new ApiError('Yêu cầu đã gửi hoặc chưa rõ kết quả. Chỉ tải lại dữ liệu, không gửi lặp.', 'OUTCOME_UNCONFIRMED', 0, true);
    const attempt = { key: crypto.randomUUID(), uncertain: false }; this.attempts.set(operation, attempt);
    try { const result = await this.api<T>(path, method, body, attempt.key); this.attempts.delete(operation); return result; }
    catch (error) {
      if (error instanceof ApiError && !error.outcomeUnknown && error.status >= 400 && error.status < 500) this.attempts.delete(operation);
      else attempt.uncertain = true;
      throw error;
    }
  }
}
const journals = new WeakMap<Api, AdminMutations>();
export function adminMutations(api: Api) { let journal = journals.get(api); if (!journal) { journal = new AdminMutations(api); journals.set(api, journal); } return journal; }
export function useAdminAction(api: Api) {
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const alive = useRef(true); const inFlight = useRef(false); const journal = adminMutations(api);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  async function run<T>(operation: string, path: string, method: string, body: unknown): Promise<T | undefined> {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError(''); setNotice('');
    try { const result = await journal.run<T>(operation, path, method, body); if (alive.current) { setNotice('Hệ thống đã xác nhận yêu cầu. Đang tải lại dữ liệu.'); return result; } }
    catch (error) { if (alive.current) setError((error as Error).message); }
    finally { inFlight.current = false; if (alive.current) setBusy(false); }
  }
  return { run, busy, error, notice, blocked: (operation: string) => journal.attempts.has(operation) };
}
export function ActionFeedback({ api, action }: { api: Api; action: ReturnType<typeof useAdminAction> }) {
  const uncertain = [...adminMutations(api).attempts.values()].some(attempt => attempt.uncertain);
  return <><Feedback error={action.error}/>{action.busy && <p role="status">Đang gửi yêu cầu… Không thao tác lặp.</p>}{action.notice && <p className="message success" role="status">{action.notice}</p>}{uncertain && <p className="message" role="status">Có yêu cầu chưa xác định kết quả trong phiên này. Tải lại trạng thái để kiểm tra; các thao tác liên quan bị chặn, không tự retry.</p>}</>;
}
export function AdminHeading({ eyebrow, title, description, refresh }: { eyebrow: string; title: string; description?: string; refresh?: () => void }) {
  return <div className="admin-heading"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2>{description && <p>{description}</p>}</div>{refresh && <button onClick={refresh}>Tải lại</button>}</div>;
}
