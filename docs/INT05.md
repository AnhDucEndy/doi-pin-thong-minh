# INT-05 · Demo đổi pin trên Windows

## Mở phiên

Dùng workspace full-stack trên PC, Docker Desktop và B3 healthy tại 127.0.0.1:5450. Giữ các cổng 5183, 8010, 8011 trống. Không chạy hai launcher trên cùng cổng. Từ CMD tại thư mục gốc, chạy

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py start --int02
```

Chờ READY, giữ cửa sổ này làm bảng điều khiển. Mở http://127.0.0.1:5183 bằng ba phiên trình duyệt riêng. Tài khoản admin, technician, customer dùng mật khẩu riêng trong accounts.private.json cạnh READY. Chỉ mở file tại máy, không đưa vào ảnh hoặc báo cáo. Không nhập mật khẩu, QR hoặc RFID cùng dòng lệnh. Khi được hỏi, nhập ở prompt ẩn.

Mỗi lần start tạo schema và ledger mới. Không nối lại phiên cũ vì khóa xác thực, boot thiết bị và trạng thái worker cần khớp với bằng chứng đang lưu. Nếu gặp STARTING_OR_UNRESPONSIVE, kiểm tra PID và cổng trước khi quyết định. Không dừng tiến trình lạ.

## Demo chính · Đổi pin bằng RFID

1. Admin mở Tổng quan, chọn **QR/RFID và giữ tài nguyên**, liên kết một mã RFID mô phỏng riêng với đúng tài khoản customer.
2. Technician chuẩn bị S01 theo [INT-02](INT02.md). Kiểm tra BMS, kích hoạt S01-B002 và khôi phục ngăn 1 trống, ngăn 2 có pin. Dùng `snapshot S01` lấy mã bằng chứng hiện hành. Không dùng mã của boot cũ.
3. Customer mở chi tiết S01 và chọn đổi pin. Nhập `rfid S01` ở launcher, đợi prompt rồi quét bằng mã vừa liên kết. Có thể thay bằng `qr S01` và mã QR một lần do Customer cấp. Chỉ dùng một phương thức cho một phiên.
4. Customer đối chiếu phiên, giữ pin và hai ngăn, kiểm tra 9.000 VND, chủ động đồng ý và thanh toán. Nhập lần lượt `payment`, `callbacks`, `payment` để chạy luồng Charge thành công. Dừng nếu kết quả không rõ. Mỗi tick có thể xử lý các bản ghi đến hạn trong schema đang chạy.
5. Chờ OPEN_RETURN. Đọc đúng trạm, loại lệnh, ID và số vừa in. Nếu thấy `command S01 1 / nack S01 1`, chọn **một** trong hai. Đổi bình thường dùng command. Chờ OPEN_SUPPLY rồi dùng command với số mới. Mỗi lệnh chỉ có 15 giây tính từ lúc Backend tạo.
6. Customer mở lịch sử và Admin mở giao dịch đã kết thúc. Đối chiếu **Đã hoàn tất** và **Đã thu phí**.

## Demo bù trừ · Chọn một nhánh trên phiên mới

Nhập `menu S01` để xem thiết bị, boot, kết quả gần nhất, lệnh và tác vụ hiện hành. Số chỉ có nghĩa trong phiên launcher này. Không đoán số kế tiếp. UUID đầy đủ vẫn dùng được. Đối chiếu ID phiên với khách hàng và ID thao tác trong chi tiết kỹ thuật. Mỗi lệnh dịch vụ cần mật khẩu Technician. Chuẩn bị ba cửa sổ và người thao tác trước khi lấy bằng chứng.

| Nhánh | Thay bước 5 ở trên |
|---|---|
| OLD_POSSESSION | Từ chối OPEN_RETURN bằng `nack S01 N`. Pin cũ vẫn ở khách. |
| OLD_RETURN | Hoàn tất OPEN_RETURN bằng `command S01 N`. Từ chối OPEN_SUPPLY bằng `nack-supply S01 M`. |

1. Tại REVIEW_REQUIRED, Customer chọn **Sao chép mã phiên**. Technician và Admin dán vào Recovery. Technician bắt đầu xác minh chưa giao pin, chuẩn bị ghi chú và đối chiếu serial.
2. Xem menu rồi chạy `verify S01 N` cho đúng lượt. Technician và Customer kiểm tra, trả lời trên UI. Technician yêu cầu cấp chứng nhận. Chỉ thực hiện khi lời chứng đúng thực tế.
3. Admin kiểm tra chứng nhận, lý do hoàn, trạng thái nguồn và thời gian còn lại. CYCLE_PROCESSED giúp nhận biết chu kỳ đã xử lý, không cấp quyền hoặc gia hạn. Nếu đủ điều kiện, Admin xác nhận hoàn tiền rồi người vận hành nhập `refund` một lần. Tải lại khoản hoàn. Chỉ tiếp tục khi SUCCEEDED.
4. Technician chọn nhánh đúng vị trí pin cũ. Xem menu và chạy `inspect S01 N`. Hai bên đối chiếu đúng pin, đúng người và xác nhận.
5. Chỉ OLD_RETURN mới cần cấp phép sau PRE. Xem lại menu, kiểm tra thời hạn rồi chạy `return S01 N` đúng tác vụ được phép. Chờ biên nhận POST và lấy hai xác nhận mới. POST không đặt lại đồng hồ PRE.
6. Technician chốt bù trừ. Sau CLOSED_COMPENSATED, xem menu và chạy `committed S01 N` để chuyển xác nhận kết thúc. Đợi giao diện hiển thị **Đã nhận Terminal ACK** trước giao dịch khác.

Thay N, M bằng số được in cho từng thao tác. Thời hạn lượt là 120 giây, bằng chứng tối đa 15 giây. Đồng hồ UI chỉ để hỗ trợ, phụ thuộc giờ hệ thống và độ trễ mạng. Khi bị từ chối, hết hạn, mất quyền hoặc không rõ kết quả, dừng và đối soát. Không tự lặp thao tác vật lý hay tài chính. Nên dùng đổi pin RFID làm demo chính và chuẩn bị ảnh bù trừ dự phòng nếu chưa tập đủ ba vai trò.

## Xem trạng thái và dừng

Ở cửa sổ CMD thứ hai tại cùng thư mục, dùng đúng cờ --int02

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py status --int02
.\.venv\Scripts\python.exe -I -B tools\int01.py stop --int02
```

Cũng có thể nhập `stop` trong launcher. Đợi STOPPED. Không xóa dữ liệu phiên. Refund và Compensation chỉ được bật tường minh trong môi trường phát triển cô lập này.

Trước buổi demo, xem Cảnh báo và Pin và BMS. Lượt OLD_POSSESSION ngày 15/12 có một BMS_STALE tại S02-B002, ngoài giao dịch S01. Pin vẫn QUARANTINED. Không bỏ qua cảnh báo của pin được chọn, tự đặt lại trạng thái hoặc coi mẫu mới là quyết định khôi phục.
