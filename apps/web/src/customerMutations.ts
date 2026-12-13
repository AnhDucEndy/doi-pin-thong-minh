import { ApiError } from './api';
import type { Api } from './api';

type Attempt = { key: string; state: 'pending' | 'uncertain' | 'done'; result?: unknown; replay?: { path: string; body: string } };
// A journal belongs to one in-memory API/session. Navigation cannot retry an
// uncertain POST with a new key. No credentials, tokens or journal go to storage.
export class CustomerMutations {
  readonly attempts = new Map<string, Attempt>();
  constructor(private api: Api) {}
  async replay(operation: string) {
    const a = this.attempts.get(operation);
    if (!a?.replay || a.state !== 'uncertain') throw new Error('Không có yêu cầu cần đối chiếu.');
    a.state = 'pending';
    try {
      a.result = await this.api(a.replay.path, 'POST', JSON.parse(a.replay.body), a.key);
      a.state = 'done';
    } catch (error) {
      a.state = 'uncertain';
      throw error;
    }
  }
  async run<T>(operation: string, path: string, body: unknown, allowReplay = false): Promise<T> {
    if (this.attempts.has(operation)) throw new ApiError('Yêu cầu đã gửi. Hãy tải lại trạng thái; không tạo yêu cầu khác khi chưa rõ kết quả.', 'OUTCOME_UNCONFIRMED', 0, true);
    const attempt: Attempt = { key: crypto.randomUUID(), state: 'pending' };
    if (allowReplay) attempt.replay = { path, body: JSON.stringify(body) };
    this.attempts.set(operation, attempt);
    try {
      const result = await this.api<T>(path, 'POST', body, attempt.key);
      attempt.state = 'done'; attempt.result = result; return result;
    } catch (error) {
      if (error instanceof ApiError && !error.outcomeUnknown && error.status >= 400 && error.status < 500) this.attempts.delete(operation);
      else attempt.state = 'uncertain';
      throw error;
    }
  }
}
const journals = new WeakMap<Api, CustomerMutations>();
export function customerMutations(api: Api) {
  let journal = journals.get(api);
  if (!journal) { journal = new CustomerMutations(api); journals.set(api, journal); }
  return journal;
}
