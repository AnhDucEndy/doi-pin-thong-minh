# Fresh-proof continuation — development result

12/12/2026 (+07), continuing the11/12 authorization. B1b/8B remains WIP.
Default Refund activation is OFF. No Frontend changes or merge.

## Contract-authorized path

P8-REF-0.1 README, Eligibility/locking, requires a new readonly inspection/
certificate plus Admin reconciliation when eligibility expires before dispatch.
P8-REC-0.3 README, Three-source proof, explicitly permits a new certificate to
refresh eligibility of the **same existing intent** under explicit Admin reconcile.
Its Supersede/reinspection section preserves predecessor linkage and permanent
union denials. RETRY_PROTOCOL.md independently controls all attempts/permits.

The implemented path reuses existing routes and strict DTOs:

1. Assigned Technician starts a legitimate readonly0.3 successor, after existing
   successor conditions hold. Expiry of a certificate alone does not bypass the
   operationTTL120s. Old REJECT/history remains; no timestamp is renewed.
2. Actual Simulator inspection, Technician attestation and owning Customer
   confirmation produce a fresh current certificate through the existing decision.
   The existing fence handover preserves all old denials without physical effects.
3. Admin calls POST `/v1/refunds/{refund_id}/reconcile`, UserBearer + UUID
   Idempotency-Key, closed ReasonAction `{expected_version,reason}`. Version is
   **Refund.version**. No certificate/permit/actor IDs are supplied by the browser.
4. Under station/resources/Payment/Refund, sorted outbox and exact session locks,
   Backend selects the current certificate, verifies its original readonly fence
   ancestry, actual complete proof/currentness, certificate hash/binding, revocation,
   issuer/witness authority and same Payment/Refund. New redemption, Refund version,
   audits and scoped job commit atomically. Any failure rolls all those writes back.

No migration/grant change is needed: existing append-only redemption PK/FKs support
multiple certificates for one existing Refund, each certificate redeemed once.
Historical migrations, frozen contracts and privilege plans are unchanged.

## Financial safety and API compatibility

- Refresh changes only Refund.version; immutable identity/money/reason/created_at,
  financial state/reference/verified_at, Payment, custody and holds are unchanged.
- REQUESTED reconcile has one narrow additive case: a **different**, valid current
  replacement certificate and provably never-claimed generation0. It creates a new
  Admin-bound job for that exact original attempt/key. Ordinary REQUESTED resend
  still409. Old unclaimed jobs are explicitly superseded through delivered_at plus
  audit; payload, attempts, next_attempt_at and created_at are not renewed/reset.
- UNKNOWN stays query/seal only. New physical proof cannot create an attempt,
  retry permission or financial redispatch. Existing query-only polling may continue.
- FAILED retry still needs the exact authoritative NEVER_PREPARED denial and
  provider-generated canonical permit. An outstanding ambiguous permission job
  blocks refresh until its exact grant is reconciled. An expired RESERVED attempt
  is sealed; it is not adopted or renewed by fresh physical proof.
- Same-key/body Admin replay returns the durable response without new redemption/
  job/version. Concurrent fresh decisions with the same version serialize; one
  succeeds and the stale decision fails. Worker claim rechecks the new Admin binding
  and source after waits and before committing its financial marker.
- New certificate revocation is checked before the redemption INSERT, returning
  evidence422 instead of relying on a database-trigger exception. The existing
  mandatory eligibility/SQL guards remain active as independent checks.

Existing RefundView, requestRefund, owning-Customer read, roles and provider wire
protocol are unchanged. The initial B4 handoff's generic REQUESTED409 rule is refined
only by the explicit fresh-certificate/never-claimed exception above. No new public
path, body field or state enum. No automatic rebind, physical action or8C finalizer.

Audits include USER `REFUND_ELIGIBILITY_REFRESHED`, `REFUND_JOB_SUPERSEDED` and existing
`ND_CERTIFICATE_REDEEMED`, with actual before/after and server-chosen child refs. Raw
reason/proof/keys/tokens are not copied into audit metadata.

## Source changes

- `services/backend/app/application/refund_processing.py`: continuation selection/
  redemption, complete source binding, child-lock ordering and Admin-bound claim.
- `tests/test_phase8b_fresh_proof.py`: three actual native scenarios, reusing existing
  B3 provisioning/seed/API/Simulator/provider fixture, naturalTTL120s.
- `tests/test_phase8b_fresh_proof_controls.py`: seven modeled negative metadata controls.
- This document. No S2, B2/provider, Frontend or historical migration source edits.

## Actual evidence

Root: `.local/pc-b1b/fresh-proof-f295147d8ace4d4d99eb9282737dc121/`.

| Receipt | Actual result | Exit |
|---|---|---|
| focused01/results.xml |17 affected B3 cases PASS;34 deselected |0|
| native01/results.xml |3 current Simulator/API/B2 + PostgreSQL cases PASS |0|
| metadata_final/results.xml |7 negative modeled metadata cases PASS |0|

The native cases use fresh schemas in the retained approved B3 container,
`127.0.0.1:5450`, database `b3_test_86a3792eed7a`, system identifier
`7718066056386408486`. Each waits for real operation expiry120s, with legitimate
current Simulator heartbeat/telemetry. No positive physical SQL/timestamp forcing.

1. REQUESTED: expired certificate refuses without a claim; real successor/current
   three-source proof; wrong version/role/revoked Admin, wrong payment/context/fence
   read-boundary faults and injected audit failure refuse/roll back; concurrent
   Admin decisions produce one redemption/job; replay adds none; generation0 and
   intent identity retained; one actual B2 effect.
2. UNKNOWN after actual B2 PREPARED/timeout: fresh proof/redemption preserves UNKNOWN;
   original attempt remains alone, zero permissions/effects and one PREPARED marker.
3. FAILED: actual lost grant response, expired canonical grant, fresh proof initially
   blocked by outstanding permission; exact replay records the old grant without
   dispatch; explicit refresh/seal denies generation1; a subsequent Admin decision
   authorizes canonical generation2, consumed once, with one B2 effect and stable
   original Refund/provider binding. Physical refresh does not renew verified_at.

Old certificates/redemptions/job bodies are retained. Actual native checks confirm
union denials, one active fence, zero command/service effects, Payment truth, old
obligation and three holds unchanged. These are native Simulator-model tests, not
Browser/independent-device OS/B5 full race acceptance.

The final early-revocation metadata check is an additional refusal-only read. Its
negative paths are verified by metadata_final; native positive evidence is retained
for the unchanged successful path rather than rerunning natural120s scenarios.

## Preservation and readiness

The12 retained verification schemas are not mutation targets. Repeatable-read,
read-only before/after hashes cover468 data tables, table ACL/ownership and function/
trigger definitions. New schemas and all evidence/ledgers are retained. Detailed
source/file hashes, raw results and preservation are in `VERIFICATION.json` and
`DATABASE_POSTCHECK.json`. No Docker create/recreate/start/stop or cleanup.

S2 remains allocation4/8. No full805, S1/S2, Browser, unrelated suite or acceptance
guard run. HEAD/index, frozen contracts, `.env`, existing evidence and Frontend ref
are preserved; no Git mutation. Test-owned mock services stop normally; their data
and logs remain evidence, not disposable cleanup candidates.

Fresh-proof development scope is ready for B5/live integration review. Remaining
work is end-to-end UI/live integration and broader B5/remaining B1b acceptance
obligations; this result closes none of those gates. Refund success still does not
release holds or establish compensated closure. Phase8C is separate, unimplemented
here, and not activated.
