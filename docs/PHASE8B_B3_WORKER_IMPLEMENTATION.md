# B3 — Refund worker development checkpoint

11/12/2026 (+07). Product-first development only. B1b is not Accepted; S2 remains
paused at allocation4/cap8. This checkpoint does not authorize production activation.

## Source and behavior

Added:

- `services/backend/app/domain/refund_protocol.py`: frozen Refund wire schemas,
  canonical fingerprints, private loopback transport and isolated target checks.
- `services/backend/app/application/refund_processing.py`: station/resource/Payment/
  Refund/session locking, certificate/redemption/source revalidation, dispatch claim,
  result application, inbox deduplication, reconciliation and permit registration.
- `services/backend/app/workers/refund.py`: committed claim before HTTP, then a new
  transaction for authenticated results. An uncertain financial claim recovers only
  through exact STATUS query. No automatic second financial POST.
- `services/backend/alembic/versions/0011_refund_retry_claim.py`: forward-only guarded
  FAILED-to-PENDING transition using the latest canonical attempt and newly redeemed
  permit. Existing immutable identity, success monotonicity and version guards remain.
  **Not executed against PostgreSQL.**
- `simulators/payment/refund_callbacks.py`: explicit delivery of B2's existing durable
  callback events, with the same event/body after response loss and durable acknowledgments.
- `tests/test_phase8b_b3_worker.py` and this document.

Modified:

- `services/backend/app/api/payments.py`: additive versioned Refund callback DTO/branch;
  original Charge DTOs remain unchanged. Legacy Refund callbacks can map only generation0.
- `services/backend/app/api/refunds.py`: explicit development reconciliation branch,
  retaining default B1 behavior and existing principal/role dependencies.
- `services/backend/app/application/no_delivery.py`: optional Refund-only recognition
  of the exact audited B1 intent's own swap version increment. It checks immutable
  certificate/redemption and request-audit before/after facts; it does not rewrite a
  source version or timestamp. All other callers retain the original version check.
  Full existing observation/provenance/freshness/quiescence checks still run.
- `services/backend/app/main.py`: default-off factory opt-in, checking settings and
  actual connected database/schema/revision before accepting development traffic.
- `services/backend/app/workers/payment.py`: Charge inbox scan explicitly excludes
  Refund events; Refund application is atomic with its inbox processed_at.
- `tools/provision_database.py`: recognize0011 with exactly the0010 grants/catalog
  inventory, no privilege expansion. Historical reference0002 behavior is unchanged.

No B2 source, historical migration, frozen contract, S2 tooling, Frontend, `.env`
or credential was edited. Only edited lines in two existing `-text` files use LF
where needed for Git whitespace checks; untouched historical line endings remain.

## Safety and recovery

Only an unclaimed REQUESTED attempt (or canonical permitted successor) can dispatch.
Claim, state/version audit and outbox marker commit before HTTP. Provider calls hold
no PostgreSQL transaction. Queries, retries and callbacks bind the exact original
charge, immutable Refund/key/reference/full amount/VND and registered attempt/generation.
NOT_FOUND/PENDING/UNKNOWN never create permission to redispatch.

Explicit UNKNOWN reconciliation is query/seal only. A later, separate fresh Admin
FAILED decision can request a permit using a stored authenticated NEVER_PREPARED
receipt. The response must carry that exact receipt. Grant/attempt registration and
permit redemption use existing append-only tables; expiry, state/version, authority
and current physical source are checked again before a financial claim.

A lost grant response can replay its exact request even after expiry. The canonical
grant/RESERVED attempt are retained as provider facts, without financial dispatch.
A later explicit reconcile can seal that attempt. Expiry or authority loss records
`REFUND_DISPATCH_BLOCKED`; neither is permission to fabricate a negative receipt.

Callback/source keys are checked at the existing API/private boundaries. Bad callback
bindings do not occupy an accepted inbox identity. Callback event-ID conflicts409;
duplicate events return a durable duplicate disposition. Query results have stable
content-addressed inbox identities. Terminal success cannot downgrade; conflicting
results generate audit and an authoritative query job. Prior-generation results
cannot overwrite the current generation. Unexpected provider integrity contradictions
remain incidents rather than permission for another financial effect.

The worker never writes Payment charge truth, batteries, reservations, custody,
Recovery closure or fences. Financial result recording does not require an interactive
session after dispatch. A fresh financial retry still revalidates its authorized
Admin decision and current source. Refund success does not close compensation.

## Actual focused evidence

Root: `.local/pc-b1b/b3-worker-65547409aef14470b1a052a00f3ba71a/`.

| Receipt | Passed / failed / errors | Exit | Scope |
|---|---|---|---|
| final_focused/results.xml |44/0/0|0| Core B3 storage/wire/guard controls at that checkpoint |
| activation_final/results.xml |6/0/0|0| Final API/worker target binding; five new synthetic catalog controls |
| permission_recovery_final/results.xml |12/0/0|0| Final affected permit/retry controls, including two new recovery cases |

These receipts cover **51 unique cases**, with overlap between runs. This is not a
single-run51/51 claim. Final source hashes and scoped changes are in `VERIFICATION.json`.
Earlier focused01 (UUID-count fixture error) and focused02 (missing DomainError handler
in the new test app) are retained along with focused03/04. Their failures were not
relabelled PASS. B2's unchanged34-case evidence is reused, not rerun in full.

Actual B2 HTTP routes and SQLite storage are used for concurrent claims, dispatch/
query binding, timeout/lost response, callbacks, duplicate delivery, permits and expiry.
Backend tests use real SQLAlchemy SQLite transactions with explicit synthetic source
fixtures and test-only BEGIN IMMEDIATE serialization. Dedicated tests exercise actual
Backend eligibility/refusal functions against synthetic stored facts. Startup catalog
receipts are synthetic. Exception boundaries simulate worker interruption; **actual B3
OS-process crash recovery, PostgreSQL locks/triggers/grants and live physical source
eligibility are NOT RUN**. They are not established by SQLite serialization or B2's
historical process probes. Payment/custody/three-hold storage facts remain unchanged
in the tested synthetic Backend storage scope.

## Activation, dependencies and B4

No Refund CLI/startup loop, environment switch or default callback delivery is enabled.
Controlled development requires explicit factory opt-ins for both B2 and Backend, and
explicit `refund.tick(..., development=True, settings=...)`. Admission requires actual
PostgreSQL database/schema named `b3_test_*`, loopback127.0.0.1 on port>=5450, matching
engine URL and revision0011. The original/retained PC and laptop destinations fail closed.

No admitted isolated B3 PostgreSQL target was provided. Needed before integration:
fresh PostgreSQL17 database/schema and credentials/runtime/migrator roles, official
migrations through0011 and verified least-privilege grants. Provisioning, migration,
seed and actual PG integration were **not performed**. Do not reuse G6/S1/S2 or protected5432.

An expired/revoked no-delivery certificate remains a hard dispatch refusal. Renewing
the physical proof and admitting/redeeming a replacement certificate for an existing
intent needs a separately verified B1-to-B3 continuation path; this checkpoint does
not add automatic certificate rebinding or timestamp renewal. Missing source, custody,
authority or contradictory provider truth cannot be waived to demonstrate retry.

B4 can build against the existing Refund read schema and Admin request/reconcile
contracts. End-to-end activation remains blocked on the isolated PG checks, complete
fresh-proof continuation evidence and the still-open B1b/8B acceptance gates. No B4 UI,
8C finalizer, provider financial network, full805, S1/S2 or acceptance suite was run.

Evidence, SQLite files and earlier failures are retained. No cleanup is proposed for
these verification artifacts. No Git stage/commit/push/merge/reset/stash was performed.
