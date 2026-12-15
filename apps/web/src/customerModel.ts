export type StationAvailability = { station_id: string; name: string; address: string; operational_state: string; available_count: number; as_of: string };
export type Swap = {
  recovery_confirmation?: import('./noDeliveryModel').Projection;
  customer_id?: string; compensation_confirmation?: import('./compensationModel').View['compensation_confirmation'];
  id: string; station_id: string; state: string; version: number; verified_via: string;
  amount_minor: number | null; currency: string; created_at: string;
  consented_at: string | null; reservation_expires_at: string | null;
  return_observed_at: string | null; pickup_observed_at: string | null;
  review_reason: string | null; closed_at: string | null;
  old_battery_id?: string | null; new_battery_id?: string | null;
  return_compartment_id?: string | null; supply_compartment_id?: string | null;
};
export type PaymentRecord = { id: string; state: string; version: number; amount_minor: number; currency: string; provider_reference: string | null };
export type QrChallenge = { challenge_id: string; station_id: string; qr_token: string; expires_at: string };
export const swapLabels: Record<string, string> = {
  VERIFIED: 'Đã xác thực tại trạm', RESERVED: 'Đang giữ pin', AWAITING_PAYMENT: 'Chờ xác minh thanh toán',
  AWAITING_RETURN: 'Chờ trả pin cũ', RETURN_ACCEPTED: 'Đã nhận pin cũ', AWAITING_PICKUP: 'Chờ nhận pin mới',
  COMPLETED: 'Đã hoàn tất', CANCELLED: 'Đã hủy', REVIEW_REQUIRED: 'Cần nhân viên kiểm tra',
  COMPENSATING: 'Đang xử lý bù trừ', CLOSED_COMPENSATED: 'Đã kết thúc bù trừ',
};
export const stationLabels: Record<string, string> = { ONLINE: 'Đang kết nối', OFFLINE: 'Mất kết nối', MAINTENANCE: 'Đang bảo trì', INACTIVE: 'Ngừng phục vụ' };
export const paymentLabels: Record<string, string> = { CREATED: 'Đã tạo khoản thu', PENDING: 'Đang xác minh', UNKNOWN: 'Chưa rõ kết quả', SUCCEEDED: 'Đã thu phí', FAILED: 'Thu phí bị từ chối' };
export const isClosed = (state: string) => ['COMPLETED', 'CANCELLED', 'CLOSED_COMPENSATED'].includes(state);
export const money = (amount: number | null | undefined, currency = 'VND') => amount == null ? 'Chưa có báo giá' : `${amount.toLocaleString('vi-VN')} ${currency}`;
export const dateTime = (value?: string | null) => value ? new Date(value).toLocaleString('vi-VN') : 'Chưa ghi nhận';
// Display countdown only. Elapsed time never changes the server's business state.
export const remaining = (expires?: string | null, now = Date.now()) => expires && Number.isFinite(Date.parse(expires)) ? Math.max(0, Math.ceil((Date.parse(expires) - now) / 1000)) : null;
export function swapsPath(active: boolean, cursor: string | null, limit = 10) {
  const query = new URLSearchParams({ active: String(active), limit: String(limit) });
  if (cursor) query.set('cursor', cursor);
  return '/v1/swaps?' + query;
}
