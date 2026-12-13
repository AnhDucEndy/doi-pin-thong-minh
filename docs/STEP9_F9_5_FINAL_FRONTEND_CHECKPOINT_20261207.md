# Step9 — Consolidated Frontend checkpoint F9.1–F9.5

07/12/2026 (+07). **Final independent Frontend verification Passed.** User đã chấp nhận F9.1–F9.4 trong exact independent scope. F9.5 đóng phần consistency và consolidated delivery; không phải live Backend/IoT/BMS, production hoặc B1b/MVP acceptance. STOP tại F9.5, không tiếp tục Phase8 hoặc tạo integration environment.

## Inventory và Git boundary

- Branch `codex/step9-independent-frontend`, HEAD/base `1882dafa16fa89fc7e4b515101a615bcf5fc9db7`; giữ toàn bộ pending increments. Không stage/commit/push/merge/reset/stash/cleanup.
- **39 Frontend files thay đổi/thêm mới**:6 tracked modified +33 untracked. Cùng7 documentation files, đề xuất commit thủ công gồm **46 exact paths**:7 tracked modifications +39 files mới. `git diff --stat` chỉ đếm tracked, không bao gồm untracked.
- [Allowlist46 file để user review/commit thủ công](STEP9_FRONTEND_COMMIT_FILES_20261207.txt):39 source/test/config Frontend, `IMPLEMENTATION_STATUS.md`, năm checkpoint và allowlist. Đây không phải lệnh Git đã chạy.
- [SHA256 inventory và final verification receipts](../apps/web/.cache/f95/final-source-inventory.json):39 changed/new files có line/byte counts, toàn bộ58 Frontend inputs, tracked diff numstat, test statistics và21 screenshot paths.
- Giữ portable Node24.22.3/npm11.19.1, package/dependencies/lockfile. Không environment preparation. Không delta Backend/simulator/migrations/frozen contracts/S1/S2 tooling. Không sửa historical reports F9.1–F9.4 để hồi tố PASS.

| Nhóm source (dưới `apps/web/src`) | Nội dung tổng hợp cần review |
|---|---|
| `main.tsx`, `navigation.ts`, `api.ts`, shared UI/models | Auth memory-only, session generation isolation, role routing, API/error/headers, GET polling và mutation journals. |
| `CustomerStations`, `CustomerSwaps`, `Payment`, `SwapProgress`; existing wrappers | Station projection, QR/expiry, reserve/cancel, explicit prepayment quote, payment/progress, active/history/detail/cursors. |
| `Admin*.tsx`, `adminModel.ts` | Accounts/explicit assignment replacement, tài sản/credentials, bốn dashboard metrics, charge reconcile và alerts chỉ đọc. |
| `Technician*.tsx`, `technicianModel.ts` | Backend-verified scope, evidence actions, BMS latest/history/chart/assessment, IoT và ACK/resolve riêng. |
| `styles.css`; role fixture suites/configs/focused tests | Consistency, responsive/a11y và isolated fail-closed verification; không dependency/framework mới. |

Recovery source0.1/0.2 và39 focused regression controls được giữ nguyên. Không triển khai Recovery0.3, Refund UI hoặc8C.

## F9.5 — phát hiện và sửa có giới hạn

Đã review source và screenshots tiêu biểu Customer/Admin/Technician của các checkpoint trước. Login chưa có ảnh lưu trước đó; final fixtures bổ sung ảnh riêng.

| Vấn đề thực tế | Thay đổi cuối |
|---|---|
| Hint/table header/footer khá nhạt; hint `#798574`/white3.87:1, focus `#8bb94c`/white2.30:1. | Giữ palette/bố cục, thêm shared tokens; muted `#52634f`/white6.45:1, focus `#326949`/white6.46:1 và warning text đậm hơn. Browser xác nhận login hint≥4.5:1. |
| Header chật ở320px, bảng/UUID dài cần thao tác bàn phím rõ hơn. | Header wrap/320px spacing, button labels wrap; giữ table scroll và thêm named focusable regions. |
| Thiếu shortcut qua header/navigation, focus forms/summary/scroll regions yếu. | Skip link tới main và focus-visible nhất quán; giữ form labels. |
| BMS thiếu SOC làm mất selector dù SOH/T vẫn có dữ liệu. | Giữ selector khi thiếu mẫu, không điền giá trị giả; thêm units và caption received-time đầy đủ. Fixture kiểm SOH/T fallback. |
| Technician còn nhãn Fault/quality/Custody lẫn tiếng Anh. | Dùng “Lỗi / chất lượng”, “Chất lượng…” và “Vị trí và người giữ (chỉ đọc)”; giữ mã state/protocol cần thiết. |

F9.5 không đổi endpoint/DTO/policy/session/mutation logic hoặc redesign scope. Các kiểm tra accessibility cơ bản không thay comprehensive WCAG audit.

## Final source verification — kết quả thực chạy

Source đã chốt trước lượt final sau đây. Chạy từ `apps/web` với portable PATH F9.1; không cài lại dependencies hoặc lặp preparation/baseline.

| Lệnh / suite | Kết quả |
|---|---|
| `npm run build` | **Passed**, exit0; `tsc --noEmit` + Vite103 modules,1.47s. [Build log](../apps/web/.cache/f95/build.log). |
| `node --test tests/admin.test.mjs tests/auth-api.test.mjs tests/customer.test.mjs tests/playwright-reporter.test.mjs tests/recovery.test.mjs tests/technician.test.mjs` | **Passed74/74**, exit0: Admin9 + Auth/API8 + Customer9 + reporter1 + Recovery39 + Technician8. [Complete log](../apps/web/.cache/f95/unit-regression.log). |
| Auth Browser | **Passed7/7**,46.6s; original6 + keyboard/skip-link/contrast/320px control. [Receipt](../apps/web/.cache/f95/auth/results.json). |
| Customer Browser | **Passed9/9**,47.0s. [Receipt](../apps/web/.cache/f95/customer/results.json). |
| Admin Browser | **Passed12/12**,46.3s; có keyboard access tới account table. [Receipt](../apps/web/.cache/f95/admin/results.json). |
| Technician Browser | **Passed16/16**,47.2s; có missing-SOC selector/unit check. [Receipt](../apps/web/.cache/f95/technician/results.json). |
| `git diff --check` | **Passed** sau source/document edits cuối. |
| Live Backend/IoT/BMS, Backend805, S1/S2, live Recovery Browser, TC/NFR/production acceptance | **Not Run**, theo scope. |

Browser command cho mỗi suite: `node node_modules/@playwright/test/cli.js test --config playwright.<suite>.config.ts --output=.cache/f95/<suite>/artifacts --reporter=line,json`, với `PLAYWRIGHT_JSON_OUTPUT_FILE=.cache/f95/<suite>/results.json`.

**44/44 Browser scenarios Passed**, không fail/skip/flaky/retry. Edge headless, existing configs/framework, loopback5179/5180/5181/5182 tách biệt; mọi `/v1/**` intercepted/fail-closed. Không proxy real API, API8000, protected5432, G6/S2, Docker/private provider hoặc live target. Browser ngoài sandbox chỉ để Edge/loopback hoạt động. Không có failed final run bị thay/che; final logs/screenshots lưu riêng với evidence các increment trước.

## Cross-role safety và FR/UC coverage

| Vai trò / boundary | Coverage trong independent UI scope |
|---|---|
| Shared Auth/RBAC | FR01–02 / UC01–02: login/logout, memory token,401 invalidation, role/view guards và stale-session isolation. |
| Customer | FR05,FR09–15 / UC05,UC09–13: availability, QR/device boundary, reserve/cancel/expiry, consent quote, payment tách handover, history/cursors và UNKNOWN/review. |
| Admin | FR02–04,FR06,FR09,FR13,FR15,FR18–19 / UC02–04,UC06,UC09,UC11,UC13,UC16–17: accounts/assets/credentials, full replacement assignments, metrics, charge reconcile, alerts chỉ đọc. |
| Technician | FR04,FR07–08,FR18–19 / UC04,UC07–08,UC16–17: scoped station/compartment, lifecycle evidence, BMS/assessment/history, operational devices và ACK/resolve. |
| Ngoài scope | FR16/UC14 Refund UI và8C; FR17 ingestion/commands vẫn thuộc adapter/Backend, browser chỉ đọc vận hành. Existing Recovery0.1/0.2 giữ nguyên, không new0.3 acceptance. |

Review không thấy lý do đổi business behavior: token/journals chỉ memory; không auto retry mutation; exact version/key/evidence DTOs; Backend owns RBAC/availability/assessment/custody/holds. Assignment PUT thay toàn bộ, không thêm expected_version. Payment SUCCEEDED/ACK/một mẫu BMS không chứng minh handover hoặc restore permission. Late-response/403/timeout controls được thực chạy qua các role suites; fixtures không chứng minh Backend enforcement.

## API gaps và nghĩa vụ khi quay lại Backend

| Gap / nghĩa vụ | Xử lý giữ nguyên và review sau |
|---|---|
| Assignment projection | Không GET current assignments: Admin soạn replacement có warning/acknowledgement/confirmation; Technician dùng detail permission checks trên public candidates. Không fake danh sách hiện tại. |
| Battery detail | Chưa có dedicated GET detail: dùng scoped list, telemetry kiểm quyền riêng;403 xóa detail cũ. |
| Evidence candidates | Chưa catalog: người kiểm tra nhập SNAPSHOT/alert UUID được phép. Không tự sinh/chọn evidence; Backend kiểm freshness/interlocks/holds. |
| Audit/metrics/credentials | Audit route chưa registered nên không live screen/fake logs. Dashboard chỉ bốn metrics, không doanh thu/tổng tài sản tự dựng. Chưa credential-list endpoint. |
| Device provisioning | Contract trả key một lần; active role routes không gọi provisioning/actuation. Giữ dispatch đúng khi review legacy modules. |
| Uncertain requests | Journal giữ block qua navigation, nhưng reload không chứng minh POST cũ chưa commit. Backend persisted state/idempotency/reconcile vẫn cần thiết. |
| Live integration | Chỉ khi được giao target/credentials/ports/data cô lập: kiểm real headers/DTOs, role revoke/assignments/ownership, races/late responses và evidence validation. Không suy TC/NFR/B1b PASS từ report này. |

Sau khi user review/commit thủ công, đối chiếu changes Backend mới hơn1882daf trước khi merge Frontend allowlist. Cần review `main.tsx` dispatch/session guards, `api.ts` metadata headers, assignment PUT, Customer quote/version/polling, Technician scoped reads/evidence DTOs và retained Recovery contracts. Không đưa pending S1/S2 tooling, `.env`, DB, ledgers hoặc historical evidence vào source commit này. Giữ nguyên Backend acceptance/approved sequencing; checkpoint không cấp authority tiếp tục Phase8.

## Final screenshots / evidence

**21 ảnh cuối** có banner **DỮ LIỆU API FIXTURE TỔNG HỢP · KHÔNG KẾT NỐI BACKEND**; toàn bộ paths trong inventory JSON. Dưới đây là ảnh tiêu biểu. Login mobile giữ intentional main-focus outline sau skip-link check. Không real credentials/Device-Key.

| Màn hình | Screenshots cuối |
|---|---|
| Đăng nhập desktop/mobile | [Desktop](../apps/web/.cache/f95/auth/artifacts/auth-shell-login-has-visib-4025e-able-hints-and-320px-layout/login-desktop-synthetic.png), [320px mobile](../apps/web/.cache/f95/auth/artifacts/auth-shell-login-has-visib-4025e-able-hints-and-320px-layout/login-mobile-synthetic.png) |
| Customer desktop/mobile | [Desktop](../apps/web/.cache/f95/customer/artifacts/customer-landing-station-p-deec3-tions-at-desktop-and-mobile/stations-desktop-synthetic.png), [Mobile](../apps/web/.cache/f95/customer/artifacts/customer-landing-station-p-deec3-tions-at-desktop-and-mobile/stations-mobile-synthetic.png) |
| Admin dashboard/transactions | [Dashboard](../apps/web/.cache/f95/admin/artifacts/admin-dashboard-projection-sidebar-and-desktop-tablet-layout/dashboard-desktop-synthetic.png), [Transactions/UNKNOWN](../apps/web/.cache/f95/admin/artifacts/admin-swap-payment-detail--db6d4-ion-never-complete-handover/transactions-unknown-synthetic.png) |
| Technician dashboard/BMS | [Dashboard](../apps/web/.cache/f95/technician/artifacts/technician-assigned-scope--2af31-n-and-desktop-tablet-layout/technician-dashboard-desktop-synthetic.png), [BMS tablet](../apps/web/.cache/f95/technician/artifacts/technician-BMS-latest-vs-h-eae88-ssessment-and-evidence-form/bms-evidence-tablet-synthetic.png) |
| Technician evidence/cảnh báo | [Maintenance](../apps/web/.cache/f95/technician/artifacts/technician-compartment-mai-21342-t-DTOs-revoke-clears-detail/maintenance-evidence-synthetic.png), [Alerts](../apps/web/.cache/f95/technician/artifacts/technician-ACK-and-resolve-a1c12--restore-pin-or-compartment/alerts-evidence-synthetic.png) |

Evidence root: `apps/web/.cache/f95/` (ignored). Giữ riêng khi chuyển máy/review: logs/screenshots/JSON không đi vào proposed source commit. `dist/` và transpiled test caches có thể tái tạo; không cleanup, giữ receipts/screenshots, dependencies, DB và historical evidence.

**Đề xuất commit thủ công:** review từng path trong [allowlist46 file](STEP9_FRONTEND_COMMIT_FILES_20261207.txt), rồi user tự stage/commit nếu chấp nhận. Chưa có Git mutation. Package/dependencies, Backend/contracts, `.env`, node_modules/dist/cache/evidence không phải commit candidates. **STOP sau F9.5 và consolidated checkpoint; không tiếp tục Phase8 hoặc tạo environment.**
