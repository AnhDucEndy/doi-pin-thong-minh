# S1/X05 — Fixture11 oracle repair và tail review — 03/12/2026

**Oracle repair PASS trong phạm vi unit verification. Actual tail BLOCKED / NOT RUN. S1/X05 vẫn 5 nhóm PASS, 1 PARTIAL; B1b chưa Accepted.**

## Oracle repair

Refund202 dùng frozen `RefundView` public projection để so response. Không sửa production serialization, API hoặc global idempotency. Giữ raw-cache SHA256, thêm public-projection SHA256 gắn với raw-cache hash; giữ principal, exact route, key, request-body hash, status và toàn bộ financial assertions. Mọi field/timestamp vẫn được kiểm, không bỏ timestamp.

`Slice.request` capture public Refund fields và parsed-response hash trước schema/oracle checks. Không capture login, headers hoặc credentials; extra field values bị loại khỏi public record, schema strict vẫn từ chối response không hợp lệ. Capture tương lai không được dùng để gọi reconstructed projection cũ của fixture11 là captured HTTP body.

| File | Thay đổi |
|---|---|
| tools/g6_business/s1_responses.py | Frozen projection và Refund-only redacted response capture |
| tools/g6_business/s1_runner.py | Capture trước oracle; giữ raw-cache hash và projection metadata khi export facts |
| tools/g6_business/s1_x05.py | Chỉ Refund202 so public projection; các binding/business guards giữ nguyên |
| tests/test_s1_x05.py | Synthetic Refund DTO đầy đủ để đi qua đúng interface, giữ business assertions |
| tests/test_s1_refund_response.py | Regression timestamp/field/identity/raw-hash và capture order/redaction |

Final focused run: **44 Passed, 0 Failed/Errors/Skipped, exit0**, 0,73s; một Starlette/httpx deprecation warning. Chứng minh `+00:00`/`Z` tương đương được chấp nhận; timestamp thực khác, field/value/identity/key/route/body/status/raw-hash sai bị từ chối. Unit test gọi `Slice.request` với fake transport để kiểm capture xảy ra trước schema refusal; không gọi đó là real HTTP evidence. Lượt43P trước đó được giữ, không cộng trùng thành87. Không rerun năm nhóm actual PASS, full805, Browser hoặc all-Guard.

Source51 fingerprint SHA256: `9556ab4efbfec8a0103077e3e5e09d5e564fcb948c97679776f6a5e32e530edb`. Historical source50 không bị ghi đè; trước sửa đã giữ exact source copies. Profile/execute/scope/vertical/adapter/native/ledger-observer startup guards và Processes lifecycle AST giữ nguyên.

## Current read-only inspection

Exact fixture/schema `phase5_test_d6d1415eaa4d`, role `g6r_d6d1415eaa4d`, G6 client `127.0.0.1:5449/g6_laptop`, expected system identifier `7712738307604140070`. Docker G6 healthy, không có owned S1/Backend/worker còn sống trong native CIM check.

Current DB rows khớp post-failure evidence: case EVIDENCE_RECORDED v6/new-pin NO/old_pin_settled=false; swap COMPENSATING v6; một immutable certificate, một redemption, một Refund REQUESTED, attempt generation0/permitNULL, REFUND outbox attempts0/delivered_atNULL. Payment SUCCEEDED, ba holds, custody và commands không đổi. Old operation đã hết hạn tự nhiên nhưng chưa consumed/cancelled. Không login, tạo boot, Admin replay, certificate mới hoặc successor trong lượt này.

Current forensic attempt chỉ sửa finite filename-set comparison đã duyệt, giữ exact owned names/exclusive-read identity guards. Sau khi lấy read handles, diagnostic dừng vì historical inventory dùng key Windows backslash nhưng helper tra key slash. Một raw payment copy được giữ; query directory rỗng, không mở SQLite engine nguồn hoặc bản copy; handles đóng qua finally. Không retry hoặc sửa thêm observer. Sáu ledger nguồn vẫn khớp failure-time SHA256. Fresh full ledger observation chưa hoàn tất, không coi last captured fence/effects trước Admin là fresh current proof.

Auto-review đã chặn một composite export do lo ngại ghi đè tên `source_frozen.json`; lệnh bị chặn không thực thi. Sau read-only path inspection, dùng ba tên additive mới, kiểm không tồn tại và no-clobber publication; không ghi bất kỳ historical source freeze nào.

## Independent feasibility verdict

**Business contract có đường successor hợp lệ có điều kiện:** swap REVIEW_REQUIRED/COMPENSATING, case chưa RESOLVED, exact expired/rejected predecessor chưa consumed/cancelled, current Technician authority và enabled device. BEGIN không có freshness guard giống certification; harness vẫn phải xác minh fresh full source/history trước thao tác đã duyệt, không giả lập freshness.

Restart simulator thật tạo boot mới. Theo frozen0.3, new-boot projection có thể append ND_CERTIFICATE_REVOKED ngay cả certificate đã redeemed, rồi chuyển current NO về UNKNOWN/tăng case version. Đây không xóa certificate/redemption hoặc undo Refund. Nếu được phép thực thi sau này, phải drain/review actual postboot state/version trước BEGIN; không suppress revocation, ép giữ case6 hoặc tái dùng same-boot envelope. Handover phải chứng minh oldboot→newboot lineage, ledger identity/history prefix và deny union theo contract.

**Official harness hiện chưa có đường tail trong scope được phép:**

- `s1_profile.py::execute`: yêu cầu full clean-seeded39/empty ledgers/unspent setup authority.
- `s1_execute.py::run`: NO_SETUP_RETRY; authority cũ đã consumed.
- Old output/child journal namespace: OUTPUT_COLLISION, child directory mkdir(exist_ok=False).
- `s1_vertical.py::ledger_root`: laptop chỉ chấp nhận output/ledgers của fresh fixture, NO_LAPTOP_HISTORY_ADOPTION.
- Existing PC continuation chỉ bind exact foreign fixtures, không phải fixture11.

Dùng output cũ gây collision; output mới không được adopt original ledger. Không sửa startup/lifecycle/adoption guards, monkeypatch paths, force fresh flag, copy ledger để giả thành authoritative, raw uvicorn hoặc xây generic recovery route để né guard. Vì vậy **không cấp tail authorization và không chạy actual business**. Conditional execution approval chưa đủ điều kiện kích hoạt; không bị tiêu thụ.

## Coverage và quyết định còn thiếu

| Nhóm X05 | Fixture | Status retained |
|---|---|---|
| Hai competing successors | 5, historical source47 | PASS |
| Successor trước old DECIDE + closure-first refusal | 7, source50 | PASS |
| Valid-start DECIDE qua natural expiry + successor/closure refusal | 8, source50 | PASS |
| Valid certificate rồi later successor | 9, source50 | PASS |
| Successor rồi old-certificate Admin refusal | 10, source50 | PASS |
| Admin intent rồi later successor/applicability | 11, source50 historical run | PARTIAL: Admin commit verified; later successor/final fence NOT RUN |

Fixture11 gốc giữ exit1/FAILED, không hồi tố exit0. Oracle fix không tự đóng nghĩa vụ chưa chạy. Cap/allocation **11/11**, không fixture12, retry, cleanup hoặc authority mới. Không S2–S5 hoặc provider Refund dispatch. Không sửa production/frozen/startup; không Git mutation. HEAD/branch/index giữ nguyên checkpoint, diff --check exit0; các known tracked modifications trước đó được bảo toàn.

Để tiếp tục, người dùng cần quyết định riêng có cho phép **một additive, fixture11-only tail entrypoint cùng startup/lifecycle namespace và original-ledger binding được guard chính xác** hay không. Chỉ thay startup restrictions trong phạm vi hẹp đã review; giữ generic launch denied, không replay setup/Admin, không đổi protocol/financial rules hoặc cấp fixture mới. Chưa triển khai extension này. Nếu không được duyệt, nghĩa vụ cuối và S1 giữ PARTIAL/BLOCKED.

## Evidence và independent verdict

Private root: `.local/g6-laptop/s1_tail_fixture11_20261203_01/`.

- final.xml, final.log, final_exit.txt; focused43 run được giữ riêng.
- source_before.json/source_before; ORACLE_SOURCE_HASHES_AFTER_20261203_01.json.
- ORACLE_REPAIR_VERIFICATION_20261203_01.json.
- CURRENT_RO_INSPECTION_20261203_01.json; CURRENT_OBSERVER_DIAGNOSTIC_20261203_01.json.
- current_ledger_observation raw/query artifacts được giữ nguyên.
- INDEPENDENT_ORACLE_AND_TAIL_SCOPE_REVIEW_20261203_01.json, SHA256 `d4b7af19a4355820b5beccd7679746a6a05b66d6ca585c38e260ff63f677377f`.

Reviewer independent_setup_review: oracle PASS trong unit-verified scope; tail EXECUTION BLOCKED; no authority issued. Original failure/markers/approvals/ledgers và historical reports giữ nguyên. STOP để người dùng quyết định; không coi báo cáo là acceptance B1b.
