# INT-02 · Đổi pin qua giao diện thật trên PC

Dùng CMD hoặc PowerShell tại workspace hợp nhất. Xem [điều kiện chạy INT-01](INT01.md). B3 phải đang healthy. Phiên INT-02 dùng cổng riêng và không nhận lại schema cũ.

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py start --int02
```

Đợi READY, giữ cửa sổ này mở để nhập lệnh Simulator. Mở http://127.0.0.1:5183 ở ba phiên Browser riêng. API ở 8010, mock ở 8011. Mở file accounts.private.json theo đường dẫn READY trên PC để lấy mật khẩu. Không gửi file này cho người khác. Không dùng tham số tự động hóa khi nhập lệnh thủ công.

## Chuẩn bị trạm S01

1. Admin kiểm tra Tổng quan, Trạm và ngăn tủ, Pin và BMS, Tài khoản.
2. Technician vào Pin và BMS, chọn Kiểm tra BMS S01-B002. Kiểm tra lịch sử và độ mới của mẫu. Chọn Xác minh đưa vào phục vụ, điền lý do kiểm tra.
3. Tại cửa sổ launcher nhập `snapshot S01`. Dán UUID sự kiện vào ID SNAPSHOT pin, gửi và xác nhận. Đợi IN_SERVICE.
4. Trong Trạm và ngăn tủ, chọn Kiểm tra trạm Trạm mô phỏng 1. Khôi phục ngăn 1 trống và ngăn 2 chứa S01-B002. Mỗi ngăn cần lý do và ID SNAPSHOT hiện hành. Kiểm tra hai ngăn ACTIVE cùng đánh giá BMS khả dụng.
5. Snapshot định kỳ cập nhật phiên bản ngăn. Nếu form vừa tải lại hay Backend từ chối version/evidence, đọc lại trạng thái, kiểm tra cảm biến và lấy ID hiện hành. Không dùng lại bằng chứng cũ hoặc lặp yêu cầu khi kết quả chưa rõ.

## Đổi pin

1. Customer chọn Trạm mô phỏng 1 có pin khả dụng, Xem chi tiết trạm → Đổi pin tại trạm này → Cấp QR một lần.
2. Trên máy riêng, bấm Sao chép mã cho bộ đọc mô phỏng. Trong launcher nhập `qr S01` trước, đợi prompt ẩn rồi mới dán mã và Enter. Không nhập mã trong dòng lệnh hoặc log. Clipboard có thể lưu lịch sử. Đợi VERIFIED.
3. Customer chọn Giữ pin và hai ngăn. Kiểm tra báo giá 9.000 VND, tích đồng ý và nhấn Đồng ý phí và thanh toán mô phỏng đúng một lần.
4. Nhập lần lượt `payment`, `callbacks`, `payment` để gửi Charge qua mock, chuyển callback và xử lý inbox. Lệnh cuối không phát sinh khoản thu mới trong luồng thành công. Không tự gửi lại khi kết quả chưa rõ.
5. Chuẩn bị sẵn cửa sổ launcher. Khi thấy `S01 OPEN_RETURN <UUID>` nhập `command S01 <UUID>` với ID thật của lệnh trả. Chỉ sau khi thấy `S01 OPEN_SUPPLY <UUID>` nhập `command S01 <UUID>` với ID mới của lệnh cấp. TTL mỗi lệnh là 15 giây từ lúc Backend tạo, thời gian còn lại khi thấy ID có thể ngắn hơn. Không nhập dấu ngoặc. Nếu hết hạn hoặc trạng thái không rõ, dừng thao tác và đọc lại trạng thái.
6. Customer xem Lịch sử đổi pin. Admin vào Giao dịch và khoản thu, chọn Đã kết thúc rồi mở chi tiết. Kiểm tra cả Đã hoàn tất và Đã thu phí.

## Trạng thái và dừng

Trong cửa sổ thứ hai, luôn giữ `--int02` để tránh điều khiển nhầm phiên mặc định.

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py status --int02
.\.venv\Scripts\python.exe -I -B tools\int01.py stop --int02
```

Dừng sau khi các thao tác đã kết thúc. Mỗi lần start tạo mới schema, tài khoản và ledger trong .local/int02. Giữ nguyên dữ liệu phiên trước. Không có resume tự động.
