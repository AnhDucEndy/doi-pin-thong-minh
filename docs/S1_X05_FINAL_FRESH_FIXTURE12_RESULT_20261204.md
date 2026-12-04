# S1/X05 — Final fresh fixture12 result — 04/12/2026

**Independent verdict: PASS trong phạm vi sáu nhóm S1/X05 được giao. B1b vẫn PARTIAL / chưa Accepted.**

## Actual fixture12

Fresh schema `phase5_test_17c2ecd29b18`, role `g6r_17c2ecd29b18`, G6 laptop client `127.0.0.1:5449/g6_laptop`, system identifier `7712738307604140070`. One official provision và legitimate setup, one-use setup authority mới, separate final gate. Final approval được publish ở READY+67,24s trong cửa sổ180s; runtime dynamic/source/session và actual three-source revalidation vẫn chạy sau gate.

Supervisor **exit0**, 00:46:58–00:52:02 ngày04/12/2026 (+07), tương ứng17:46:58–17:52:02 UTC ngày03/12; lifecycle COMPLETED, cả7 owned children exit0, all_owned_waited=true, không journal/secondary/teardown error. Lượt resume chỉ thu hồi kết quả và review, không launch/replay. Current CIM không còn owned process; Docker G6 healthy.

| Bước / oracle | Actual evidence |
|---|---|
| Three-source proof / certificate | Simulator + Technician + Customer hợp lệ; một certificate |
| Admin first | HTTP202; OS PID3720, PostgreSQL PID15921/xid16706; commit17:49:22.681673 UTC, trước certificate valid_until17:49:32.862396 |
| Public response / idempotency | Actual parsed HTTP capture có đủ public fields; public hash khớp frozen RefundView projection; raw-cache hash được giữ và bind riêng; principal/route/key/request/status đều khớp |
| Natural expiry | Operation TTL đúng120s, hết hạn17:51:13.856707 UTC; không sửa timestamp/freshness |
| Later successor | HTTP200; OS PID22668, PG PID15929/xid17947; commit17:51:16.102196 UTC sau expiry |
| Case / swap | Certificate case5→6; Admin giữ case6, swap5→6 COMPENSATING; successor6→7; accepted read-only receipt7→8 |
| Atomic audit / idempotency | Admin thêm đúng2 success audits và1 idempotency row; successor thêm đúng1 audit và1 idempotency row |
| Financial preservation | Một REQUESTED Refund, một redemption, một generation0 attempt/permitNULL; original certificate/Refund/redemption/attempt/outbox không đổi qua successor/final receipt |
| Inert outbox | Một REFUND message, attempts0/delivered_atNULL; payment worker không dispatch REFUND |
| Invariants | Payment SUCCEEDED; custody/battery rows và ba holds chưa release giữ nguyên; old_pin_settled=false |
| Fence / effects | Same boot; generation1→2, old fence CLOSED/new ACTIVE, union3 denials, hai receipts; physical effects0/provider Refund effects0; một initial mock charge setup |

Đây là **time-separated Admin-first ordering**, không tuyên bố DB lock overlap giữa hai quyết định không thể cùng còn eligibility sau expiry. Old certificate vẫn là immutable historical/redeemed evidence; không biến thành fresh proof hay tạo financial intent thứ hai.

Actual public parsed-response hash: `04be93b3a56b8e7a01ab823f7b152f773949abf592e94c81a5d03297958aefde`. Raw cached JSON hash riêng: `8bd948d7fe19c2962d6549ea5488a746b861938f9180737d0c3bb2aa9a0570e2`. Capture được ghi trước oracle; không tái dựng rồi gọi là captured response như giới hạn của failed fixture11.

## Consolidated sáu nhóm

| Nhóm | Fixture | Exact source scope | Verdict |
|---|---|---|---|
| Hai competing successors |5|47-file historical scope|PASS retained|
| Successor trước old DECIDE + closure-first refusal |7|50-file reviewed scope|PASS retained|
| Valid-start DECIDE chờ qua natural expiry, successor + closure-after refusal |8|50-file reviewed scope|PASS retained|
| Valid DECIDE/certificate trước later eligible successor |9|50-file reviewed scope|PASS retained|
| Successor trước old-certificate Admin refusal |10|50-file reviewed scope|PASS retained|
| Valid Admin intent trước later eligible successor |12|Current51-file final12 scope|PASS actual|

Không rerun năm nhóm cũ; reviewer revalidated result/marker hashes. Hai closure refusal orders nằm trong7/8, không cộng thành fixture mới. Exact per-group result/marker hashes được ghi trong independent consolidated JSON.

Fixture11 giữ original **FAILED/PARTIAL, exit1**, Admin commit và consumed authorities nguyên trạng, không tạo fixture11 PASS marker hoặc historical-ledger tail route. Fresh12 thay nghĩa vụ semantic còn thiếu; không hồi tố failure. Allocation/cap **12/12**, remaining0, không fixture13 hoặc retry.

## Source, tests và preservation

So với oracle51 trước đó, chỉ sửa finite budget/scenario/sequencing trong `s1_profile.py`, cùng affected CLI test/control bindings. Existing provisioning controller được bind exact12→X05_10 bằng additive local controller; business runner không xây lại. Generic startup/adoption/one-use/security denials giữ nguyên; không sửa production, migrations, frozen contracts, timeout, financial/custody rules.

- Affected binding pytest: **9 Passed**, exit0, XML/log giữ nguyên.
- Native Windows venv/CIM/real WAL pre-business controls: **5 Passed/exit0** (positive+replay và wrong scenario/budget/replacement/index13 refusals). Database/business edges synthetic, không gọi chúng là actual business scenarios.
- Oracle44 focused tests: retained từ exact unchanged projection/capture/oracle components, không rerun/cộng trùng; repaired oracle đã được actual12 kiểm chứng.
- Không full805, Browser, all-Guard hoặc S2–S5 trong lượt này.
- Final51 source fingerprint trước/sau/current khớp: `388919d076c9b7ed6f0d4fbd8c709d1efad8243f8fa65f4694c49c121477dcda`.
- **14.582 historical S1 files** byte-hash nguyên vẹn;11 old PostgreSQL schemas full content digests/old roles/schema records giữ nguyên; held PHASE5 environment SHA631098... giữ nguyên.
- Một read-only display command parse pretty JSON theo từng dòng lỗi; độc lập test/native/actual không lỗi, metadata reader được sửa, không rerun tests/business. Independent review có metadata Unicode/JSON-key display diagnostics trước record publication; lịch sử giữ lại, không sửa source/expected results để ép PASS.

Git vẫn WIP branch `wip/phase8b-b1b-transfer-20261119`, HEAD `128441a601af15ca3a1cfafea404b585edf2fdb9`; index rỗng, diff --check exit0 với known CRLF warnings. Không đổi EOL policy, stage/commit/push, reset/cleanup hoặc xóa dữ liệu. Các known dirty files/evidence giữ nguyên. Docs checkpoint này được ghi sau technical freeze, không đổi code fingerprints.

## Independent verdict và evidence

Reviewer `independent_setup_review`: **PASS_IN_VERIFIED_S1_X05_SIX_GROUP_SCOPE**.

- Fixture12 marker `.local/s1-laptop/authorizations/fixture12.verified.json`, SHA256 `5a17d0513e2ecbb4aa6bddb98892814636d0a729e78867652ce3d5230a69b00b`.
- Consolidated `.local/g6-laptop/s1_final_fixture12_20261204_01/actual12/INDEPENDENT_S1_X05_VERDICT.json`, SHA256 `793c9448de157d03426720fd65d7739d67317a5befd661606aca4154ef02bc97`.
- Runtime `.local/s1-laptop/fixture12-20261204-17c2ecd29b18/`: original approvals/consumed markers, S1_VERTICAL_RESULT, race_result, actual Refund response capture, transaction correlation, source revalidation, snapshots, fence assertions và lifecycle.
- Private report root `.local/g6-laptop/s1_final_fixture12_20261204_01/`: binding XML/native results, additive decisions, source fingerprint, historical baseline; actual12/ chứa stdout/stderr/exit, ACTUAL_VERIFICATION, TRANSACTION_EVIDENCE, CLUSTER_AFTER_EXECUTION/PRESERVATION, FINAL_SOURCE_AND_PRESERVATION.

Không còn gap trong **sáu nhóm S1/X05 đã giao**. Không suy kết quả này thành nghiệm thu B1b/G5/G6/G7 hoặc toàn Phase8B. Các gate khác và S2–S5 tiếp tục theo scope/phê duyệt riêng; không tự bắt đầu. STOP sau báo cáo.
