# B4 Backend Refund API — Frontend handoff

11/12/2026 (+07). FR16/UC14, frozen P8-REF-0.1. Backend contracts for independent
Frontend development; not production activation or B1b/B2/B3/B4 acceptance.
Frontend worktree was not edited or merged.

## Public API

| Method/path | Allowed roles | Required headers | Request | Success |
|---|---|---|---|---|
| POST `/v1/payments/{payment_id}/refund` | ADMIN | UserBearer, UUID `Idempotency-Key`, JSON Content-Type | ReasonAction; expected_version = **Payment.version** |202 RefundView, initially REQUESTED |
| GET `/v1/payments/{payment_id}/refund` | ADMIN; owning CUSTOMER | UserBearer | None |200 RefundView |
| POST `/v1/refunds/{refund_id}/reconcile` | ADMIN | UserBearer, UUID `Idempotency-Key`, JSON Content-Type | ReasonAction; expected_version = **Refund.version** |202 current RefundView; durable reconciliation job accepted |

UserBearer means `Authorization: Bearer <user access token>` from the existing
login flow. Never send Device-Key, Service-Key or Payment-Key from the browser.
Technician cannot request, reconcile or read Refund. A Customer cannot mutate
Refund or read another customer's Payment/Refund.

ReasonAction is a closed object:

```json
{"expected_version": 3, "reason": "Admin explanation visible to the customer"}
```

`expected_version` is an integer>=1, not a string or boolean; `reason` is a
nonempty string. Do not add amount/currency, certificate/proof/permit IDs,
actor/role, attempt/generation, desired state or physical/custody flags. Server
selects and validates the current source. Do not put secrets or private notes
in the customer-visible reason.

Use one UUID key for one submission, retaining the exact body when retrying a
lost HTTP response. Same principal/route/key/body returns the durable response;
different body with that key409. Another key does not create a second Refund
for the same Payment. A new explicit Admin decision uses a new key and current
resource version; this is not automatic financial retry authorization.

## Response projection

The existing strict RefundView/Refunds projection is unchanged:

| Field | Type |
|---|---|
| id, payment_id, requested_by, provider_key | UUID strings |
| provider_reference | string or null |
| state | REQUESTED / PENDING / UNKNOWN / FAILED / SUCCEEDED |
| amount_minor | integer, full original verified charge |
| verified_at | date-time or null |
| reason | string, original Admin request reason |
| version | positive integer |
| created_at | date-time |

No extra currency field: use the original Payment.currency (VND). `provider_key`
is the contract's stable intent identifier, not an authentication key. No raw
certificate, receipt, permit, ledger, password, token or provider credential is
included. The read endpoint returns404 when no Refund exists; do not synthesize
a FAILED Refund from404.

## States and UI semantics

- REQUESTED: intent accepted, not financially dispatched.
- PENDING: durable financial claim exists; a response can still be uncertain.
- UNKNOWN: unresolved. NOT_FOUND/PENDING from a provider or a network timeout is
  not FAILED, and must not cause a new Refund/POST automatically.
- FAILED: authoritative failure for one attempt. A separate fresh Admin
  reconciliation may obtain a provider-owned canonical permit, subject to current
  proof/authority. Do not enable a generic resend button that creates a new intent.
- SUCCEEDED: verified financial truth; late failure cannot downgrade it.

HTTP202 means accepted intent/job, never completed refund. UNKNOWN reconciliation
is query/seal only even if it later resolves FAILED. A later fresh FAILED decision
is required before a permitted successor attempt. Poll GET for server truth after
reload/response loss; do not infer completion from an ACK, status202 or timeout.

Refund success leaves the original Payment SUCCEEDED. It does not release holds,
transfer custody, clear the device fence or close compensation. These remain 8C
obligations; no compensated/closed success screen may be inferred from Refund alone.

## Errors

Errors use the existing `{code,message,correlation_id,details}` envelope.

| HTTP | Representative code/meaning | Frontend handling |
|---|---|---|
|401| AUTH_REQUIRED / SESSION_INVALID / SESSION_REVOKED | Reauthenticate; retain submission identity |
|403| FORBIDDEN | No role/ownership permission; no client-side bypass |
|404| RESOURCE_NOT_FOUND | Payment/Refund absent |
|409| VERSION_CONFLICT / STATE_CONFLICT / IDEMPOTENCY_CONFLICT | Refresh current resource; preserve ambiguous financial truth |
|409| REFUND_RETRY_NOT_AUTHORIZED / REFUND_RESULT_MISMATCH / REFUND_PERMIT_EXPIRED / REFUND_PERMIT_CONSUMED | Retry/receipt conflict; not permission for a new financial identity |
|422| VALIDATION_ERROR / REFUND_EVIDENCE_REQUIRED / EVENT_STALE / CONFIG_NOT_READY | Correct input or obtain real fresh source; never renew timestamps locally |
|503| DATABASE_UNAVAILABLE | Operation outcome can be ambiguous; GET/replay same key/body as appropriate |

The B3 helper's evidence-required mapping is corrected to422, matching the frozen
appendix. Default B1 reconciliation remains fail-closed; successful development
reconciliation is enabled only in the admitted isolated B3 environment.

## Activation and native evidence

Refund dispatch/callback/reconcile development activation remains default-off.
Backend factory requires an explicit isolated-development opt-in; the worker
requires explicit tick activation. This is not controlled by a browser header.
Private mock routes and callback delivery are also explicit. No production
environment, historical target or Frontend feature was activated.

Native evidence root:
`.local/pc-b1b/b3-pg-86a3792eed7a49f18bc0cc72b3e2b7c5/`.
See its result report/verification for exact passing runs and limitations. The
tests use actual PostgreSQL, current authenticated Simulator/API proofs, actual
B2 HTTP/SQLite and scoped OS process controls; no real hardware or financial
provider. This does not replace B5/acceptance races or historical full regression.

## Fresh-proof continuation implemented (12/12/2026 update)

1. Keep the original intent, attempt history, expired certificate/redemption,
   existing outboxes and permanent device fence. Do not replay requestRefund to
   make a replacement intent.
2. Obtain a contract-valid new readonly0.3 operation/proof through existing
   Backend/Simulator/Technician/Customer paths. A certificate's15s expiry alone
   does not bypass the existing operation successor rules (including TTL120s,
   REJECT/contradiction and predecessor linkage). Do not reuse old timestamps.
3. Issue a new certificate from the actual current three-source proof and
   compatible durable quiescence/fence lineage.
4. Implemented: under a fresh Admin reconciliation transaction and
   current versions, select/fully validate the current replacement certificate,
   append its redemption for the **same existing Refund**, and bind a new scoped
   job to it. Retain original job/certificate references, perform all final
   source/authority checks, and keep UNKNOWN work query-only. No client DTO change
   or automatic rebinding is allowed.
5. Focused/native verification is recorded in
   [Fresh-proof continuation](PHASE8B_FRESH_PROOF_CONTINUATION.md):17 affected B3,
   seven negative metadata controls and three native PostgreSQL/Simulator/API/B2
   cases passed. This scoped evidence does not waive remaining acceptance gates
   or enable default activation.

REQUESTED reconciliation is permitted **only** with a different valid replacement
certificate and a provably never-claimed generation0. The Backend selects the
certificate and appends its redemption for the same Refund; it supersedes old
unclaimed jobs and binds the new job to the fresh Admin decision and original
attempt/key. Ordinary REQUESTED resend remains409. No retry endpoint, certificate
body field, automatic timestamp renewal or additional intent is introduced.
UNKNOWN remains query/seal-only; fresh proof never authorizes redispatch. FAILED
still requires authoritative NEVER_PREPARED denial and the canonical provider
permit. Pending ambiguous permission work must be reconciled by its exact identity
before replacement. Version remains Refund.version and all existing RBAC,
idempotency, source/current-session/fence checks remain in force.

B4 Frontend can implement the stable read projection and gated Admin forms now.
B5 and activation still require remaining B1b/8B acceptance obligations and live
integration verification. No 8C finalizer is included.

## Compensation closure limitation (12/12/2026)

There is no newly authorized/public8C closure API or projection at this checkpoint.
`CLOSED_COMPENSATED` exists in the baseline enum but cannot be inferred from
Refund.state=SUCCEEDED. Existing `/v1/swaps/{swap_id}/recovery/settle` retains its
refund-present refusal; readonly0.3 evidence cannot settle old custody or release
the permanent no-delivery fence. A separate approved old-obligation and terminal
fence protocol is required before exposing a compensated closure action. See
[Phase8C implementation scope and decisions](PHASE8C_COMPENSATION_FINALIZATION.md).
