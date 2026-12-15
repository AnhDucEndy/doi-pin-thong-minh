import { dateTime, swapLabels } from './customerModel';

const steps: Record<string, string> = {
  VERIFIED: 'Đã xác thực tại trạm. Giữ pin và hai ngăn để nhận báo giá từ hệ thống.',
  RESERVED: 'Đang giữ tài nguyên. Chấp thuận phí trước khi trả pin; chưa có bằng chứng bàn giao.',
  AWAITING_PAYMENT: 'Đang xác minh thanh toán mô phỏng. Chưa cho phép bàn giao pin.',
  AWAITING_RETURN: 'Chờ trả đúng pin cũ vào ngăn nhận và đóng cửa. ACK chưa xác nhận đã trả pin.',
  RETURN_ACCEPTED: 'Backend đã xác minh pin cũ và cửa nhận đóng. Đang kiểm tra điều kiện cấp pin.',
  AWAITING_PICKUP: 'Chờ lấy pin mới từ ngăn cấp và đóng cửa. Chỉ hoàn tất khi Backend xác minh đủ bằng chứng.',
  COMPLETED: 'Đổi pin mô phỏng đã hoàn tất: Backend đã xác minh cả hai bước bàn giao.',
  REVIEW_REQUIRED: 'Cần nhân viên kiểm tra. Tài nguyên tiếp tục được giữ; không tự mở thêm ngăn hoặc thu thêm phí.',
  CANCELLED: 'Backend đã xác nhận hủy phiên. Không tiếp tục giao nhận theo phiên này.',
  COMPENSATING: 'Backend đang xử lý bù trừ. Chưa xác nhận hoàn tất và không tự giải phóng tài nguyên.',
  CLOSED_COMPENSATED: 'Backend đã xác nhận kết thúc bù trừ. Xem trạng thái phiên được ghi nhận.',
};

const reasons: Record<string, string> = {
  COMMAND_OBSERVATION_MISMATCH: 'Pin quan sát không khớp với phiên đổi. Dừng cấp pin và chờ nhân viên kiểm tra.',
  SWAP_RETURN_EVIDENCE: 'Bằng chứng trả pin chưa đầy đủ, hết hạn hoặc không còn khớp trạng thái hiện tại.',
  SWAP_SUPPLY_INTERLOCK: 'Pin cấp hoặc trạng thái ngăn không còn đủ điều kiện. Pin đã trả vẫn được ghi nhận.',
  SWAP_PICKUP_EVIDENCE: 'Chưa đủ bằng chứng hợp lệ để xác nhận nhận pin. Không cấp thêm pin.',
  COMMAND_REJECTED: 'Thiết bị đã từ chối lệnh. Vui lòng cung cấp mã phiên cho kỹ thuật viên để kiểm tra.',
  COMMAND_TIMEOUT: 'Hết thời gian chờ lệnh hoặc thao tác vật lý. Chưa xác nhận bàn giao thành công.',
};

export function SwapProgress({swap}: {swap: {state: string; review_reason?: string | null; return_observed_at?: string | null; pickup_observed_at?: string | null}}) {
  return <section aria-label="Tiến trình đổi pin" aria-live="polite">
    <h4>Tiến trình đổi pin mô phỏng</h4><p className={swap.state === 'REVIEW_REQUIRED' ? 'message error' : 'message'}>{steps[swap.state] ?? 'Trạng thái chưa được hỗ trợ trên giao diện. Hãy tải lại và chờ nhân viên xác minh; chưa thể kết luận hoàn tất.'}</p>
    <small>Trạng thái Backend: {swap.state} · {swapLabels[swap.state] ?? 'Chưa xác định'}</small>
    {swap.review_reason && <p role="alert">{reasons[swap.review_reason] ?? 'Hệ thống yêu cầu kiểm tra: ' + swap.review_reason}</p>}
    <ol className="handover-steps"><li className={swap.return_observed_at ? 'observed' : ''}><strong>Trả pin cũ</strong><p>{swap.return_observed_at ? 'Đã xác minh trả pin: ' + dateTime(swap.return_observed_at) : 'Chưa có thời điểm xác minh trả pin từ Backend.'}</p></li><li className={swap.pickup_observed_at ? 'observed' : ''}><strong>Nhận pin mới</strong><p>{swap.pickup_observed_at ? 'Đã xác minh nhận pin: ' + dateTime(swap.pickup_observed_at) : 'Chưa có thời điểm xác minh nhận pin từ Backend.'}</p></li></ol>
    <p className="hint">ACK, timeout và thanh toán thành công không thay thế bằng chứng giao nhận. Chỉ Backend quyết định vị trí pin và kết thúc phiên.</p>
  </section>;
}
