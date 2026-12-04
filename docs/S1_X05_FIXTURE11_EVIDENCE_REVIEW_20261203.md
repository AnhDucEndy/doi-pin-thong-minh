# S1/X05 — Fixture11 evidence review — 03/12/2026

**Kết luận: S1/X05 PARTIAL/BLOCKED — 5 nhóm PASS, 1 nhóm PARTIAL.** Lượt này chỉ đọc và phân loại evidence. Không sửa source/oracle, không chạy lại setup/Admin request, không cấp authority hoặc fixture mới. B1b chưa Accepted.

## 1. Actual execution và điểm dừng

Fixture11: `phase5_test_d6d1415eaa4d`, role `g6r_d6d1415eaa4d`, output `.local/s1-laptop/fixture11-20261202-d6d1415eaa4d/`. Client endpoint `127.0.0.1:5449/g6_laptop`, system identifier `7712738307604140070`. `inet_server_port=5432` trong export là cổng bên trong PostgreSQL container; không phải kết nối protected host5432.

Supervisor chạy 03/12/2026 03:44:10–03:46:57 UTC (10:44:10–10:46:57 +07), **exit1**. Lifecycle FAILED, write-probe exit0; sáu child còn lại được supervisor terminate/wait exit1 theo failure policy; all_owned_waited=true, secondary/teardown errors rỗng. Current native CIM không thấy supervisor/owned S1 process còn sống. Stdout rỗng, stderr và PRIMARY_FAILURE/FAILURE_SUMMARY được giữ nguyên.

Failure: `s1_x05.py::check_redemption → check_positive_idempotency`, `X05_POSITIVE_IDEM_BINDING` (line434), **sau Admin HTTP202 và DB commit**. Không phải Admin transaction rollback. Setup và final execution authorities đều đã consumed, không được tái sử dụng. Không có S1_VERTICAL_RESULT/race_result/fixture11.verified PASS.

## 2. Root cause và exact binding

Oracle yêu cầu đồng thời principal, route, key hash, request hash, status và raw cached response hash khớp response công khai. Đối chiếu actual committed row với exact grant/request:

| Predicate | Actual result |
|---|---|
| Principal / Admin actor | MATCH |
| POST route / exact payment UUID | MATCH |
| Idempotency key SHA256 | MATCH |
| Request-body SHA256 | MATCH |
| Committed status / HTTP status | MATCH: 202 |
| Raw cache response hash vs public representation | MISMATCH |

Khác biệt duy nhất khi tái dựng bằng **frozen RefundView**:

- Cache: `created_at = 2026-12-03T03:46:55.181470+00:00`.
- Public model: `created_at = 2026-12-03T03:46:55.181470Z`.
- Cùng một UTC instant; các field còn lại giống nhau.
- Cache SHA256: `69d66e0e05a507f6833f6793c66e30526174fc7fa6a897262ebdb2267a5f2528`.
- Public projection SHA256: `a4f90abb9441127cddf165bb928e61d5f98e7f7cfc372e09b8036d539030febd`.

`identity.idempotent` cache `jsonable_encoder(execute())`; Refund API dùng `response_model=RefundView`, serialize UTC sang Z. Oracle so hai serialization layers bằng hash JSON thô. **Phân loại: tooling/oracle defect.** Chưa có bằng chứng production transaction, authorization hoặc financial defect từ mismatch này.

Giới hạn: raw HTTP response body không được giữ. Public projection/hash được tái dựng bằng chính frozen schema, không được gọi là captured wire evidence. HTTP202, assertion failure, cache và source pipeline là evidence hiện có; không có replay để lấy body mới.

## 3. Những gì đã commit

Request `a5c5a96538c8421a8aba1852cfe0203f`; Backend OS PID29280, supervisor15812, PostgreSQL PID8697, xid15351. Native child journal ghi station-lock acquisition rồi **after_commit lúc03:46:55.633804 UTC**. Actor/session khớp grant; session hợp lệ tại transaction, không suy quyền mới từ trạng thái phiên sau đó.

| State / delta so với certificate_after | Read-only result |
|---|---|
| Certificate | 1, immutable, đã có đúng1 redemption |
| Refund | 1 REQUESTED, version1; provider_reference/verified_at NULL |
| Attempt registry | 1, generation0, permit_id NULL |
| REFUND outbox | 1, attempts0, delivered_at NULL; inert |
| Success audits mới | 2: REFUND_REQUEST_CREATED, ND_CERTIFICATE_REDEEMED |
| Success idempotency mới | 1, đúng Admin request |
| Recovery case | version6→6, EVIDENCE_RECORDED, new_pin_delivered=NO |
| Swap | version5→6, COMPENSATING theo frozen first-intent transition |
| Payment / holds | SUCCEEDED, ba holds chưa release |
| Old-pin obligation / custody | old_pin_settled=false; battery/custody rows không đổi |
| Operation / closure | 1 operation; không successor, không consume/closure mới |

Hai outbox rows tổng cộng gồm CHARGE setup cũ và REFUND intent mới; không nhầm count2 thành hai Refund. Không có provider Refund dispatch trong journal; REFUND delivery/attempt counters vẫn0. Initial mock charge là legitimate setup, không phải Refund effect.

Last captured accepted Simulator/certificate-time ledger: ACTIVE fence generation1, một receipt, command effects[0], service entries rỗng, action ledger rỗng. DB command rows sau lỗi không đổi. **Không có fresh post-failure SQLite engine query.** Vì vậy đây là effects/fence đã ghi nhận ở boundary trước Admin, không đổi tên thành live post-failure observation. Successor/fence generation2 của nhóm này chưa chạy.

## 4. Diagnostic limitations và preservation

Read-only export đầu tiên lỗi UUID serialization trước khi ghi export; chỉ sửa cách serialize metadata sang JSON, không sửa source hoặc chạy business. Diagnostic được giữ additively.

Một forensic-copy diagnostic bị chặn tại STABLE_FILE_SET: WindowsPath sorting không phân biệt hoa/thường nhưng sorted string names có phân biệt, làm ordered-list comparison sai với cùng sáu filenames. Đã STOP trước copy/query; raw/query directories rỗng được giữ nguyên, read handles đã đóng. Không sửa/retry forensic branch. Không mở source SQLite engine, checkpoint, immutable mode hay xóa sidecars. Sáu file ledger vẫn khớp hash trước/sau diagnostic.

Read-only full-content/digest comparison xác nhận **10 schema cũ và role/schema records không đổi**. Final preservation: source50/controller khớp freeze; 4.102 historical files và known dirty PHASE5 environment file giữ nguyên bytes. Index rỗng, HEAD `128441a601af15ca3a1cfafea404b585edf2fdb9`, WIP branch không đổi. Các tracked modifications cũ được giữ; không stage/commit/push hoặc đổi EOL policy.

Source freeze SHA256: `b1567dca81fc2c6657294c6203bbd4f04fa50f5c986a30249f01eab2a4868f58`.

## 5. Consolidated sáu nhóm X05

| Nhóm | Fixture / source scope | Kết quả thực tế |
|---|---|---|
| Hai competing successors | 5; historical47 scope | PASS retained, không rerun |
| Successor trước old DECIDE; closure-first refusal | 7; source50 | PASS, independent final review |
| Valid-start DECIDE qua natural expiry; successor rồi closure refusal | 8; source50 | PASS, independent final review |
| Valid DECIDE/certificate rồi successor hợp lệ về sau | 9; source50 | PASS; chronology/exit0 đã thu hồi sau Pause |
| Successor trước old-certificate Admin refusal | 10; source50 | PASS; actual PG waiter, HTTP422, không Refund mới |
| Valid Admin intent trước later successor | 11; source50 | PARTIAL: Admin commit verified; runner FAILED; later successor/applicability và fence handover NOT RUN |

Fixture6 vẫn historical FAILED, không hồi tố PASS. Hai closure refusal orders đã nằm trong fixture7/8. Không dùng một nhóm thay bằng chứng cho nhóm khác. Fixtures9/11 dùng meaningful time-separated order, không bịa hai đồng thời hợp lệ; certificate cũ ở fixture10 đã hết hạn tự nhiên tại thời điểm successor hợp lệ.

Budget **11/11, remaining0**. Không fixture12, recovery authority, reset marker hay allowance mới. Lượt chẩn đoán này không chạy focused/full/Browser tests. Evidence review không đổi runner exit1 thành PASS. S1/X05, G5/G6/G7 và B1b vẫn PARTIAL.

## 6. Phương án tối thiểu — chỉ đề xuất, chờ người dùng quyết định

1. Phê duyệt riêng sửa oracle tại Refund endpoint: so public response với frozen RefundView projection, giữ raw-cache hash và toàn bộ principal/route/key/request/status/business assertions. Không bỏ timestamp; regression phải từ chối timestamp thực khác, field khác hoặc binding sai. Nên giữ redacted Refund response/hash trước oracle để lần sau không thiếu wire evidence.
2. Công nhận đúng scope Admin-first commit từ evidence hiện có; không cần tạo lại certificate/Refund hay replay request để chứng minh commit đó.
3. Nghĩa vụ **later eligible successor/applicability + final fence/transaction/idempotency invariants sau Admin** còn bắt buộc. Current consumed authorities không cấp quyền chạy tail; cap11 đã hết. Cần quyết định execution strategy riêng của người dùng trước mọi actual continuation. Không triển khai cơ chế recovery, cấp authority hoặc mở rộng budget trong lượt này; chưa có đường continuation được phê duyệt để tuyên bố S1 hoàn tất.

## Evidence

Private local root: `.local/g6-laptop/s1_shape_repair_20261202_01/fixture11/diagnosis_20261203_01/`.

- POST_FAILURE_DB.json; ADMIN_BINDING.json; ADMIN_COMMITTED_DELTA.json.
- ADMIN_TRANSACTION_CHILD_EVENTS.json; PRESERVATION.json; ENDPOINT_CONTEXT.json.
- LAST_CAPTURED_LEDGER_EVIDENCE.json; SOURCE_LEDGER_PRESERVED_AFTER_DIAGNOSTIC.json.
- CLUSTER_AFTER_FAILURE.json / CLUSTER_PRESERVATION.json; FINAL_PRESERVATION.json.
- READONLY_EXPORT_DIAGNOSTIC.json; ledger_snapshot_01/FORENSIC_DIAGNOSTIC.json.
- INDEPENDENT_FIXTURE11_CLASSIFICATION.json + INDEPENDENT_CLASSIFICATION_ADDENDUM.json.

Independent reviewer: `independent_setup_review`, verdict PARTIAL/BLOCKED. Classification SHA256 `25bb946a6684c7f20826c5cca823f847264e01c69c2cde38f0ee3264dd1813dd`. Original lifecycle, stdout/stderr, PRIMARY_FAILURE, FAILURE_SUMMARY, grants, native child events và consumed markers giữ nguyên trong fixture/output roots. Public summary này không thay thế raw evidence.
