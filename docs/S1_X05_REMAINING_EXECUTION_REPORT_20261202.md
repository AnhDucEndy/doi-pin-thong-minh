# Remaining S1/X05 — execution checkpoint

02/12/2026 (+07). **S1/X05 BLOCKED — fixture6 FAILED in tooling; fixtures7–10 NOT RUN.**

STOP was applied. No source repair after the actual failure, no retry, no fixture7 allocation, no budget increase or waiver. B1b remains WIP / NOT ACCEPTED.

## Reused and new work

Fixture5's actual competing-successor PASS, exit0, remains historical evidence on its frozen47 source: [fixture5 report](S1_PORTABILITY_AND_FIXTURE5_RESULT_20261202.md). It was not executed again.

New scenario-specific tooling:

- `tools/g6_business/s1_x05.py`: exact scoped Technician/Customer/Admin routes; runner-only station-lock barriers and transaction callbacks; five meaningful orders; actual-evidence revalidation and numeric/audit/idempotency/fence oracles.
- `s1_profile.py`: finite indices6–10, exact profile/public/manifest scenario binding and previous independently verified fixture gate.
- `s1_execute.py`, `s1_scope.py`, `s1_vertical.py`, `s1_responses.py`: explicit remaining-X05 dispatch, bounded source-pause responsiveness and exact response/refusal checks. Production Backend/frozen/startup guards remain unchanged.
- Focused controls in `tests/test_s1_x05.py`, `test_s1_dispatch_cli.py`, `test_s1_fresh_profile_control.py`; ignored sequential controller `.local/g6-laptop/x05_fixtures_20261202.py`.

Final pre-execution controls: **29 pytest Passed,0 Failed/Errors/Skipped, exit0**, and **3 native Windows/CIM fresh6 CLI controls PASS**, each supervisor exit0. CLI controls exercised dispatch/replay and scenario/previous-review refusal with synthetic DB/business edges. Earlier17/24-pass iterations are not added again. The retained development `oracles.xml` has17Passed/7Errors (missing UUID import in the synthetic fixture, corrected before final controls); the first native6 control had a synthetic allocation-path setup error. These records were not deleted or relabeled.

Independent tooling, finite manifest, actual provisioning/current setup and final execution reviews passed in their stated scopes before the actual failure below. Those reviews do not override the new observed defect.

## Actual fixture6

Schema `phase5_test_e937c8e08f36`; dedicated role `g6r_e937c8e08f36`; output `.local/s1-laptop/fixture6-20261202-e937c8e08f36/`.

New evidence: `.local/g6-laptop/s1_x05_remaining_20261202_01/fixture6/`.

| Stage | Actual result |
|---|---|
| One finite plan / independent manifest review | PASS; plan exit0 |
| One official provision /0010 seed / dedicated-role admission | PASS; exit0 |
| Full39 seeded contents / fresh ledger ownership / setup review | PASS |
| Finite setup UUID and separate final execution gate | Issued once and consumed; retained, not reusable |
| Legitimate login/QR/reserve/charge/NACK setup | Completed; Payment SUCCEEDED, three holds |
| Immediate post-approval source/Tech authority revalidation | PASS; `FINAL_DYNAMIC_REVALIDATION.json` |
| New0.3 operation and actual Simulator receipt | Committed; exactly one SIMULATOR NO_DELIVERY_INSPECTION |
| Technician attestation | **NOT SENT**: local grant/route code raised TypeError first |
| Customer attestation / three-source proof / DECIDE / closure / successor race | NOT RUN |
| Supervisor | **exit1**,13:01:03.708–13:03:22.978 (+07) |
| Owned lifecycle | FAILED, all owned children waited; no secondary teardown errors |

Actual stdout/stderr/final exit are `supervisor.stdout.log`, `supervisor.stderr.log`, `supervisor_exit.json`. Original `PRIMARY_FAILURE.json`, `FAILURE_SUMMARY.json`, `S1_PROCESS_LIFECYCLE.json`, approvals/consumed markers and accepted receipt are preserved in the fixture. No S1_VERTICAL_RESULT/PASS or fixture6 verified marker was created.

Final approval occurred before operation/receipt, but did not stand in for evidence: the runner performed its actual post-gate stable/source/session revalidation. It then stopped before the first human attestation; no unverified proof was promoted.

## Confirmed defect and coverage limit

`s1_x05.py::scoped_route`, line35, indexes `row['station_id']`. Actual `Policy.owned()` returns the first tuple from `Policy.query()`'s default psycopg row factory. The new consumer incorrectly assumed a mapping. Customer and Refund branches have the same latent assumption.

This is a **tooling integration/data-shape defect**, not a demonstrated production Recovery/custody/authorization defect. The synthetic scope fixture returned dictionaries and masked the mismatch. I missed this integration assumption; the independent review also acknowledged the miss.29 focused passes and pre-business CLI controls were insufficient to establish this real row-consumer path.

No fix was applied after the actual failure. A future minimal repair should use explicit selected columns/tuple unpacking (or an independently checked mapping helper) in the new consumers and verify Technician/Customer/Admin with actual psycopg row shapes. Do not change the global Policy.owned contract, weaken an oracle or rewrite failed evidence to obtain a pass. Any further execution authority requires a separate user decision.

## Read-only post-failure validation

- Case OPEN, version3, new-pin UNKNOWN, old_pin_settled=false; swap REVIEW_REQUIRED, version5.
- Payment SUCCEEDED; three holds unreleased. `CUSTODY_PAYMENT_HOLDS_PRESERVED.json` directly compares all battery/custody, payment, hold and command rows with pre-execution `review_before.json`: exact unchanged.
- One OPEN_RETURN, REJECTED; one operation; one accepted Simulator inspection, zero human attestations. Receipt says read_only=true/effect_count_delta0, command effects[0], service entries empty. No physical action was dispatched.
- Certificates, Refunds, Refund attempts/redemptions and closure intents/receipts all0. Audit has ND_OPERATION_CREATED1 and ND_INSPECTION_ACCEPTED1; no successor/certificate/redemption/closure success.
- All2655 historical files independently byte-hashed unchanged; all pre-existing G6 schema contents and roles preserved. Frozen49 sources remain exact, SHA256 of `source_frozen.json`: `6d741038f05ca3f9503ffecb21f1bc99e3bfadda2525abd7afe837975a0aaac2`.
- Ledger main/WAL/SHM inventory was hashed without opening source SQLite through the engine. No cleanup, reset, marker overwrite, protected5432 query or Git stage/commit/push.

Evidence: `POST_FAILURE_DB.json`, `CLUSTER_AFTER_FAILURE.json`, `FINAL_FAILURE_VALIDATION.json`, `CUSTODY_PAYMENT_HOLDS_PRESERVED.json`. An initial read-only export failed before publication because strict JSON did not accept native UUIDs; `READONLY_EXPORT_DIAGNOSTIC.json` preserves that fact. Only evidence serialization was normalized for a repeated read-only collection; business execution and source were not retried/changed.

## Consolidated X05 matrix and budget

| Fixture | Meaningful order | Status |
|---|---|---|
|5 | Two competing successors, one200/one409, one current context and fence handover | Historical actual PASS; linked above |
|6 | Closure-first refusal → successor-before-old DECIDE, actual queued PG orders | **FAILED before this sequence**; only base setup/operation/receipt completed |
|7 | Valid-start old DECIDE through natural expiry/refusal → successor; successor-first closure refusal | NOT RUN / BLOCKED |
|8 | Valid DECIDE then later legitimately eligible successor | NOT RUN / BLOCKED |
|9 | Successor then old-certificate Admin redemption refusal | NOT RUN / BLOCKED |
|10 | Valid Admin redemption then later eligible successor/applicability control; inert outbox | NOT RUN / BLOCKED |

Allocation is **6/10**. Only4 slots remain while all5 remaining orders (including failed row6) are still open. Previous-PASS sequencing also blocks fixture7. Current authority cannot complete this matrix without a new user decision about the failed committed fixture and budget/coverage constraints. No fixture11, automatic recovery, reuse of consumed authority or waiver is authorized or performed.

Independent reviewer `independent_setup_review` confirmed **S1/X05 EXECUTION BLOCKED**, the exact tooling root cause, numeric state/audits, lifecycle, source/historical preservation and budget shortfall. No final acceptance of S1/X05 or B1b is proposed. No S2–S5, full805/Browser/all-Guard or production/frozen-contract implementation occurred. Stop at this checkpoint.
