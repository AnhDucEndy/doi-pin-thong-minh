# B2 — Private durable mock Refund provider

11/12/2026. Development scope under the product-first authorization. B1b remains
WIP; this implementation does not close its acceptance gates or activate Refund
dispatch. Normative behavior is P8-REF-0.1, including RETRY_PROTOCOL.md.

## Integration boundary

`simulators.payment.main.create_app` retains its existing Charge behavior and
defaults. Refund routes are absent by default. Development callers must explicitly
pass `enable_refunds=True` **and an explicit workspace SQLite path**. The existing
CLI and environment do not enable Refund. Tests use fresh isolated paths; do not
point development callers at historical ledgers.

Opt-in installs authenticated POST `/mock/v1/refunds` and GET
`/mock/v1/refunds/{provider_key}`, using the existing X-Service-Key check. Baseline
requests retain their closed wire schema and generation-zero behavior. Versioned
requests require matching `X-Refund-Protocol: P8-REF-0.1`, exact frozen schemas and
the prescribed attempt/reconciliation HTTP idempotency identity. No keys or
credentials are included in this document.

## Durable behavior

- The existing successful Charge must match payment, original provider reference,
  full amount and VND. A payment has one Refund master, stable refund/key/reference
  and cumulative simulated financial effect count at most one.
- SQLite `BEGIN IMMEDIATE` serializes binding, attempts, negative reconciliation,
  permits and effects. Refund connections use foreign keys and synchronous FULL.
  Charge's existing ledger implementation is unchanged.
- PREPARED commits before an effect. Only the original live handler can finish
  that preparation. Restart, duplicate POST and query cannot redispatch ambiguous
  work. A committed effect, terminal result, journal entry and callback event are
  one SQLite transaction. Loss of the HTTP response is resolved by exact query.
- FAILED retry requires an authoritative NEVER_PREPARED receipt, denial tombstone
  and journal binding. Provider-generated successor attempt and permit are
  canonical; TTL is exactly 15 seconds, without renewal. Valid consumption and
  PREPARED are atomic. Immediate mock decline occurs before preparation, durably
  denies that attempt and makes its unconsumed permit unusable.
- STATUS NOT_FOUND is unresolved. Only explicit SEAL_UNACCEPTED may deny a
  never-prepared attempt. PREPARED/UNKNOWN cannot be converted to FAILED to retry.
  Old attempt responses remain historical; master SUCCEEDED does not downgrade.
- New SQLite tables: refund_masters, refund_attempts, refund_permits,
  refund_http_requests, refund_journal and refund_callback_events. Callback events
  are recorded durably; delivery is not implemented by B2. Journal hashes support
  provenance checks; they are not protection against an administrator rewriting
  the storage file.

Mock scenarios: success, failure before preparation, timeout with UNKNOWN,
lost-response after commit, delayed completion and interruption after PREPARED.
There is no real financial provider or physical effect.

## Focused verification

`tests/test_phase8b_b2_provider.py` is standalone with `--noconftest`, disabled
pytest plugin autoload and cache provider, disabled dotenv, and new ignored
`--basetemp`. It uses real SQLite files, authenticated in-process HTTP, concurrent
connections, separate Python processes, an actual process termination after
PREPARED, and actual 15-second permit expiry. It does not use PostgreSQL.

Evidence: `.local/pc-b1b/b2-provider-47d02db1ba4e479b91edc161679c4682/`.
`focused02/results.xml` and `focused02/exit.json`: **34 passed**, zero failures,
errors or skips; pytest exit 0. `focused01` stalled at TestClient under sandbox
and was interrupted without a terminal test result; it is retained. The second
wrapper failed only while printing Unicode log text after writing the successful
pytest receipt; this is recorded separately from pytest exit 0. No source change
occurred between these invocations.

## Remaining B3/acceptance work

B3 must implement Backend dispatch claims, source/session/certificate/redemption
and current quiescence revalidation, outbox handling, append-only permit receipts
and consumption, authenticated result/callback application and query-only UNKNOWN
reconciliation. The provider's private authentication and charge checks do not
replace those Backend authorization gates. Existing guards are unchanged.

Refund success changes neither Payment's successful charge truth nor custody,
holds, physical fences or compensation closure. B2 provides no worker dispatch,
callback delivery, B4 UI or 8C handling. Activation and end-to-end acceptance remain
separate work; focused provider PASS is not B1b/B2 product acceptance.

No dependency installation or PostgreSQL target was needed. S2 source/evidence
and allocation 4/8 are retained. No cleanup is performed: keep these SQLite files,
logs and XML as evidence rather than treating them as disposable caches.
