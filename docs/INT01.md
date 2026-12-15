# INT-01 · Chạy thử full stack trên PC Windows

Từ thư mục gốc của workspace hợp nhất, dùng CMD hoặc PowerShell. Cần Docker Desktop, B3 đang healthy tại 127.0.0.1:5450, profile riêng của PC đã có, Python trong .venv, Node portable 24.22.3 trong .local/pc-b1b/toolchain và dependencies apps/web đã cài. Launcher kiểm tra đúng container, image, volume, network, port, PostgreSQL 17.12 và system identifier 7718066056386408486. Không dùng .env gốc.

**Cửa sổ 1** — chạy và giữ cửa sổ này mở

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py start
```

Chờ READY rồi mở http://127.0.0.1:5173. Mở riêng file accounts.private.json ở đường dẫn in bên cạnh READY bằng trình soạn thảo trên PC. Dùng tên admin, technician hoặc customer và mật khẩu tương ứng. Không gửi file này, chép vào báo cáo hoặc commit. Nếu dùng nhiều vai trò, mở các phiên Browser riêng.

**Cửa sổ 2** — xem thông tin khởi động khi launcher còn phản hồi, rồi dừng khi đã dùng xong

```bat
.\.venv\Scripts\python.exe -I -B tools\int01.py status
.\.venv\Scripts\python.exe -I -B tools\int01.py stop
```

Mỗi start tạo schema b3_test_* mới bằng provisioning chính thức, Alembic 0012_compensation, grants và seed. Tài khoản và ba ledger riêng nằm trong .local/int01/<schema>/. Không hỗ trợ resume. Stop gửi yêu cầu đến phiên hiện tại và đợi dừng, giữ nguyên PostgreSQL và dữ liệu. Nếu trạng thái FAILED hoặc không phản hồi, kiểm tra thư mục phiên trước khi quyết định tạo phiên mới. Không chạy song song với tools/dev.ps1 trên cùng cổng.

## Thao tác chủ động trong cửa sổ 1

Vite chuyển /v1 và /health đến FastAPI 8000. Mock 8001 và các service chỉ dùng loopback. Refund và Compensation chỉ bật trong launcher này. Device worker tự xử lý inbox, thời hạn và tiến trình swap. Mỗi Simulator giữ nguyên boot và SQLite trong suốt phiên. Hai worker tài chính chạy một tick trên outbox trống trước khi mở API. Sau READY, nhập lệnh cụ thể bên dưới và nhấn Enter. Một tick có thể xử lý **mọi** bản ghi đến hạn thuộc worker đó trong schema hiện tại.

| Lệnh | Tác dụng |
| --- | --- |
| payment | Chạy một tick Charge với mock |
| refund | Chạy một tick Refund theo guards hiện có |
| command S01 UUID | Thực hiện đúng lệnh thiết bị mô phỏng đang được phép, theo ID được in khi poll |
| tasks S01 | Liệt kê loại tác vụ và operation ID hiện có |
| verify S01 UUID | VERIFY_NO_DELIVERY_INSPECT của 0.3 |
| inspect S01 UUID | COMPENSATION_INSPECT |
| return S01 UUID | COMPENSATION_RETURN sau chứng thực PRE và ủy quyền hợp lệ |
| committed S01 UUID | Kiểm tra COMPENSATION_COMMITTED và gửi TERMINAL_ACK |
| stop | Dừng phiên |

Thay UUID bằng ID thật. Với bốn thao tác service, nhập mật khẩu Technician tại prompt ẩn. Seed phân công Technician cho S01. Các thao tác này không thay quyết định của người dùng trên API/UI. Không tự phát lại lệnh khi kết quả chưa rõ. Freshness 15 giây và TTL 120 giây giữ nguyên. Không coi READY là bằng chứng đã kích hoạt pin, khôi phục ngăn, hoàn tất swap hay bồi hoàn. INT-02 cần chuẩn bị tài nguyên qua nghiệp vụ thật và xác minh các luồng đó.

Kiểm tra INT-01 dùng đăng nhập, /v1/me và đăng xuất qua Vite cho từng vai trò. ready.json chứa kết quả tại thời điểm khởi động. status kiểm tra nhịp launcher và hiển thị bản ghi này. stopped.json chỉ được ghi sau khi các service đã dừng bình thường.
