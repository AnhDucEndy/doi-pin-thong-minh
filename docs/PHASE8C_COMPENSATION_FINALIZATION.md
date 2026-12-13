# Phase8C — compensation prerequisites and blocked finalization

12/12/2026 (+07). Product-first development. **PARTIAL — finalizer BLOCKED by
contract decisions**, not accepted or activated. B1b/8B WIP; S2 allocation4/8 is
unchanged. Frontend worktree is untouched.

## Approved semantics and actual boundary

- [GD2 invariant8](../doi-pin-giai-doan-2/database/INVARIANTS.md): verified Refund
  SUCCEEDED **and evidenced settlement of the old-pin obligation** are necessary
  for CLOSED_COMPENSATED. When the old pin was never received, actual proof that
  the Customer still holds the correct old pin is required. A charge failure
  without physical effect belongs to CANCELLED, not compensated closure.
- [AD-04b](../doi-pin-giai-doan-2/diagrams/AD-04b.puml) and
  [SM-03b](../doi-pin-giai-doan-2/diagrams/SM-03b.puml) establish the aggregate
  terminal state and reservation release after both conditions; financial success
  alone leaves review/compensation open. It never means successful new-pin delivery.
- [P8-REF eligibility](implementation-contracts/P8-REF-0.1/README.md): keep the
  existing refund-present Recovery guards; safe old-pin processing after Refund
  belongs to8C. Payment remains SUCCEEDED; immutable financial history is retained.
- [P8-REC-0.3 durable quiescence](implementation-contracts/P8-REC-0.3/README.md):
  certificate/operation expiry and Refund success do not release the fence;
  **“Future8C owns a separately approved terminal release/old-obligation path.”**
  Readonly0.3 cannot perform physical/custody/hold/old-settlement writes.
- The baseline OpenAPI `settleRecovery` path covers technical old-pin processing,
  but contains no8C protocol branch for this frozen fence/Refund context. Actual
  `recovery.settle` rejects readonly0.3 operations and then rejects existing
  Refunds before legacy custody writes. Existing0.2 closure only cancels an
  operation with no effects; it does not resolve compensation or release holds.

No dedicated approved8C design/overlay was found in the workspace. The baseline
aggregate predicate does not define the missing protocol, version bindings or
authorized action. This implementation does not invent those decisions or remove
the guards to make a positive fixture possible.

## Implemented independent business prerequisite

`app/domain/compensation.py:verified_refund` validates trusted, consistently read
Backend financial rows against an actual processed receipt. It checks:

- Exact swap/Payment/Refund/attempt/inbox identities and numeric versions.
- Verified SUCCEEDED charge and Refund, full positive integer amount and VND.
- Immutable original charge reference for a provider response; exact Refund key,
  refund reference, current registered attempt and generation.
- Existing frozen ProviderResponse/RefundCallback validation, canonical payload
  SHA256, processed inbox identity, FINAL/effect_count1 for a provider response.
- Aware decision/verification timestamps, refusing missing or future verification.

It returns an immutable allowlisted financial evidence reference, with no raw
receipt, provider credential or closure/dispatch capability. Accepted versioned
callbacks remain compatible with their existing schema, which does not contain
an original-charge-reference field. The callback is trusted only as a processed
Backend inbox record with the existing B3 immutable charge/Refund binding.

This is an **internal, presently unwired prerequisite**, not a new API, source
freshness check, authorization or complete closure predicate. Callers must supply
the latest registered attempt and authoritative rows; client input cannot supply
these facts. A future approved finalizer must gather them under the shared lock
order and revalidate along with current physical/source/session/fence evidence.
Durable financial truth does not inherit a15s physical-proof expiry. No financial
writer, custody transfer, hold release, terminal swap/case writer, migration,
grant, worker hook, provider call or default activation was added.

## Decisions required before the remaining writer can be implemented

These are proposals for user approval, **not adopted contracts**:

| Decision | Minimum proposed scope | Why required |
|---|---|---|
| Old pin never accepted | Specify a versioned readonly old-possession proof under the active0.3 fence, real current Simulator + assigned Technician + owning Customer evidence, exact old serial/custody and same Refund lineage | VERIFY_NO_DELIVERY only proves no new delivery; legacy settlement refuses Refund and0.3 cannot attest old obligation |
| Old pin already accepted | Specify the permitted technical return-to-owner operation, current custody/pre-post evidence, effect authority and compatibility with permanent new-supply denials | Existing refund-present interlock cannot safely be removed; no approved post-refund physical authorization/settlement transition exists |
| Terminal fence | Define exact device/backend closure handshake, station epoch/version, durable cached-task denials and late-command handling; determine whether terminal fence remains installed or is retired with permanent denials retained | Existing0.2 no-effect closure cannot close0.3, and Refund success cannot clear it |
| Final decision and API | Prefer extending existing technical `settleRecovery` only if approved; fix role/ownership, exact operation/case/swap/Refund versions, idempotency result, resolved-case semantics, audits and atomic three-hold release with CLOSED_COMPENSATED | Baseline names a swap state and broad technical route but not this new protocol's DTO/authority or detailed terminal Recovery transition |

After those decisions, implement the smallest versioned path plus official
forward migration/grants only if needed. Keep sorted station/user/resource/
Payment/Refund/session locking, current authority/source checks after waits,
rollback-safe state/audit/idempotency and permanent denial preservation. No
certificate TTL, fence, authority or source version may be renewed implicitly.

## Actual verification

Evidence: `.local/pc-b1b/phase8c-dad1377fe3224d259d634e1737b7a03d/`.

- `focused01/results.xml`, `run.log`, `FOCUSED_EXIT.json`: **37/37 PASS, exit0**.
  Modeled financial rows: exact binding/amount/reference, unverified/UNKNOWN/
  failed truth, wrong attempt/generation, tampered or rehashed invalid receipts,
  callback compatibility, timestamp checks and absence of input mutation.
- `NATIVE_READONLY.json`: **3/3 read-only controls PASS**, runtime
  `doi_pin_runtime`, actual PostgreSQL17.12 on127.0.0.1:5450, database
  `b3_test_86a3792eed7a`, system7718066056386408486. Two retained Simulator/API/B2
  histories have matching processed SUCCEEDED receipts; the UNKNOWN history is
  refused. These are reused historical histories, not three new business runs.
- All three inspected fixtures still have unresolved old obligation, three holds,
  COMPENSATING and no closed_at. Financial evidence is not counted as closure.
- `DATABASE_BEFORE.json` / `DATABASE_AFTER.json`: read-only preservation of all15
  retained schemas, table data/ACL/owner and selected role attributes. See final
  `VERIFICATION.json` for comparison and exact source/evidence preservation.

**NOT RUN / BLOCKED:** positive old-pin settlement after Refund, atomic compensated
closure, closure RBAC/stale-version refusal, concurrent finalization, partial-write
rollback and closure lost-response/crash idempotency. Their writer/protocol is not
approved; modeled financial tests do not prove these properties. No new physical
or provider effect, schema/fixture, migration or container was created. Simulator
history is model evidence, never real hardware evidence.

## Delivery and next step

The B4 handoff now describes implemented fresh-proof continuation, including the
narrow REQUESTED replacement-certificate/never-claimed exception; ordinary resend
still409. No new8C method/path/role/DTO or compensated-success screen is handed off.

B2/B3/B4 and fresh-proof development can proceed to their scoped B5/live
integration review without enabling default dispatch or declaring acceptance.
8C finalization and an end-to-end compensated closure demo remain blocked on the
decisions above. Existing B1b/S2 and final MVP obligations remain open. No full805,
S1/S2, Browser, provider Refund dispatch or Git operation was run here. All caches
and evidence are retained; no cleanup is proposed for historical proof.
