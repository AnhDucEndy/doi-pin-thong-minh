export type Role = 'ADMIN' | 'CUSTOMER' | 'TECHNICIAN';
export type User = { id: string; username: string; role: Role; state: 'ACTIVE' | 'LOCKED' | 'INACTIVE'; version: number; created_at: string };
export type LoginResponse = { access_token: string; user: User };
export type Page<T> = { items: T[]; next_cursor: string | null };
// Existing feature adapters remain compatible while endpoints gain explicit DTOs.
export type Api = <T = any>(path: string, method?: string, data?: unknown, key?: string) => Promise<T>;

const messages: Record<string, string> = {
  QUIESCENCE_REQUIRED: 'QUIESCENCE_REQUIRED — Chưa xác minh được thiết bị đã xử lý xong các lệnh và sự kiện. Hãy kiểm tra lại trạng thái và hạn bằng chứng trước khi quyết định.',
  REFUND_RETRY_NOT_AUTHORIZED: 'REFUND_RETRY_NOT_AUTHORIZED — Backend chưa cho phép retry khoản hoàn. Tải lại trạng thái; không tạo intent mới.',
  REFUND_EVIDENCE_REQUIRED: 'REFUND_EVIDENCE_REQUIRED — Cần nguồn bằng chứng hợp lệ và mới từ Backend; không tự đổi timestamp.',
  REFUND_RESULT_MISMATCH: 'REFUND_RESULT_MISMATCH — Kết quả hoàn không khớp, cần đối soát.',
  REFUND_PERMIT_EXPIRED: 'REFUND_PERMIT_EXPIRED — Authority đã hết hạn; không tự tạo hoặc gia hạn.',
  REFUND_PERMIT_CONSUMED: 'REFUND_PERMIT_CONSUMED — Authority đã được sử dụng; tải lại trạng thái.',
  EVENT_STALE: 'EVENT_STALE — Bằng chứng đã cũ; cần quy trình lấy bằng chứng thực mới.',
  CONFIG_NOT_READY: 'CONFIG_NOT_READY — Chức năng chưa được Backend cấu hình/kích hoạt.',
  INVALID_CREDENTIALS: 'Thông tin đăng nhập không đúng hoặc tài khoản không khả dụng.',
  LOGIN_LIMITED: 'Đã vượt giới hạn đăng nhập. Vui lòng thử lại sau 15 phút.',
  SESSION_REVOKED: 'Phiên đã kết thúc. Vui lòng đăng nhập lại.',
  SESSION_INVALID: 'Phiên đã hết hạn. Vui lòng đăng nhập lại.',
  LAST_ADMIN: 'Cần giữ ít nhất một quản trị viên đang hoạt động.',
  USER_REFERENCED: 'Tài khoản đang giữ pin, có phân công hoặc giao dịch cần xử lý.',
  VERSION_CONFLICT: 'Dữ liệu đã được cập nhật. Hãy tải lại danh sách.',
  RESOURCE_CONFLICT: 'Mã định danh đã tồn tại hoặc dữ liệu đang được sử dụng.',
  EVIDENCE_REQUIRED: 'Chưa có đủ bằng chứng thiết bị mới, hợp lệ để thực hiện thao tác.',
  ACTIVE_TRANSACTION: 'Tài nguyên đang bị giữ hoặc liên quan đến giao dịch chưa kết thúc.',
  UNRESOLVED_ALERTS: 'Còn cảnh báo chưa xử lý; ACK không phải đã giải quyết.',
  BATTERY_CUSTOMER_HELD: 'Không thể ngừng pin đang do khách giữ.',
  STATE_CONFLICT: 'Trạng thái hiện tại không cho phép thao tác này.',
  FORBIDDEN: 'Bạn không có quyền thực hiện thao tác này.',
};

export class ApiError extends Error {
  constructor(message: string, public code: string, public status: number, public outcomeUnknown = false) {
    super(message); this.name = 'ApiError';
  }
}

export function createApi({ token, onUnauthorized, fetcher = fetch, timeoutMs = 30_000 }: {
  token: string | null; onUnauthorized: () => void; fetcher?: typeof fetch; timeoutMs?: number;
}): Api {
  return async <T,>(path: string, method = 'GET', data?: unknown, key?: string): Promise<T> => {
    // Only same-origin application API paths may receive the session token.
    if (!path.startsWith('/v1/') || path.includes('://')) throw new ApiError('Đường dẫn API không hợp lệ.', 'INVALID_PATH', 0);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const mutation = method !== 'GET';
    const uncertain = mutation ? ' Kết quả thao tác chưa xác định. Hãy tải lại trạng thái trước khi tiếp tục.' : '';
    try {
      const response = await fetcher(path, { method, signal: controller.signal, headers: {
        'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(key ? { 'Idempotency-Key': key } : {}),
      }, ...(data !== undefined ? { body: JSON.stringify(data) } : {}) });
      if (response.status === 401 && path !== '/v1/auth/login') onUnauthorized();
      const result = await response.json().catch(error => {
        if (controller.signal.aborted) throw error;
        return null;
      });
      if (!response.ok) {
        const code = typeof result?.code === 'string' ? result.code : `HTTP_${response.status}`;
        const fallback = response.status === 403 ? messages.FORBIDDEN : response.status === 401 ? messages.SESSION_INVALID
          : response.status === 404 ? 'Không tìm thấy dữ liệu hoặc dữ liệu nằm ngoài phạm vi truy cập.'
          : 'Dịch vụ chưa xử lý được yêu cầu. Hãy tải lại trạng thái.';
        const unknown = mutation && response.status >= 500;
        throw new ApiError((messages[code] ?? fallback) + (unknown ? uncertain : ''), code, response.status, unknown);
      }
      if (!result || typeof result !== 'object') throw new ApiError('Phản hồi dịch vụ không hợp lệ.' + uncertain, 'INVALID_RESPONSE', response.status, mutation);
      if (path.includes('/telemetry') && response.headers.has('X-Battery-Available')) {
        result.assessment = { available: response.headers.get('X-Battery-Available') === 'true', at: response.headers.get('X-Battery-Assessed-At'), limits: (response.headers.get('X-BMS-Limits') ?? '').split(',').map(Number) };
      }
      if (response.headers.has('X-Dashboard-Poll-Seconds')) result.poll_interval_seconds = Number(response.headers.get('X-Dashboard-Poll-Seconds'));
      return result as T;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      const timeout = controller.signal.aborted;
      throw new ApiError((timeout ? 'Yêu cầu quá thời gian chờ.' : 'Không kết nối được dịch vụ.') + uncertain, timeout ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR', 0, mutation);
    } finally { clearTimeout(timer); }
  };
}
