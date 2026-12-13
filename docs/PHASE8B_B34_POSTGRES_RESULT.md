# B3 PostgreSQL integration / B4 Backend result

11/12/2026 (+07). Scoped product development verification, not B1b/8B acceptance.

## Isolated target

- Project/container: `doi-pin-b3-86a3792eed7a` / `doi-pin-b3-86a3792eed7a-db-1`.
- PostgreSQL17.12, existing local official `postgres:17` image; no pull.
- Loopback `127.0.0.1:5450`; database `b3_test_86a3792eed7a`.
- System identifier `7718066056386408486`.
- New retained volume `doi-pin-b3-86a3792eed7a_postgres17_data` and network
  `doi-pin-b3-86a3792eed7a_default`; no historical data mounts/copies.
- New CSPRNG credentials in ignored private configuration only. No credentials in
  this report. No original/laptop secrets or `.env` changes.

Official provisioning roles/grants and Alembic through0011 completed, exit0.
Bootstrap catalog:39 tables,26 application triggers, runtime admission PASS.
Runtime/migrator are nonsuperuser, no CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS.
Runtime has no schema CREATE, Refund DELETE/money UPDATE or audit UPDATE. Public
schema CREATE and database public CONNECT/TEMP were restricted on this new target.

## Actual execution

Evidence root: `.local/pc-b1b/b3-pg-86a3792eed7a49f18bc0cc72b3e2b7c5/`.

| Run | Actual result | Exit | Interpretation |
|---|---|---|---|
| native01 |6 PASS /1 FAIL, stopped before final case|1| PID observer mismatch after an actual exit91; not an overall PASS |
| DIRECT_PYTHON_SMOKE.json |PID/parent/import binding PASS|0| Verified underlying interpreter + existing explicit venv dependency path |
| native02 |4 PASS,6 deselected|0| Both crash controls plus evidence422 and successful retry after mock restart |

**10 unique native cases have passing evidence across these runs**, not one10/10
invocation. The earlier failed schema/marker/JUnit/log are retained, not relabelled
or recovered. Twelve schemas remain: bootstrap, seven native01 and four native02.

Verified:

- Actual PG concurrent claims: PG waiter906 blocked by holder888 on an advisory
  lock; committed financial dispatch/effect once. Full samples retained.
- Actual no-delivery proof via current Simulator/API/Technician/Customer helpers;
  Charge setup uses actual B2 HTTP instead of the helper's fixed mock outcome.
  No SQL constructs positive custody/no-delivery proof or refreshes timestamps.
- Actual0011 rejects unpermitted FAILED-to-PENDING and accepts canonical permitted
  claims. Actual PG rejects permit redemption exactly at expires_at, then accepts
  legitimate unexpired consumption.
- Full retry success after explicit restart of the owned mock from failure to
  success, preserving its SQLite denial/charge/master history. This is a test fault
  configuration change, not automatic financial retry or ledger rewriting.
- Lost response resolved by STATUS; authenticated callback/inbox dedup and bad-money
  refusal; one provider effect and unchanged charge/custody/three holds.
- Two real Backend OS-process exits91/92 before HTTP/after provider acceptance;
  exact OS PID/parent/executable and PG PID captured. Recovery only queries the
  original attempt. Before-HTTP remains UNKNOWN/zero effect; after-acceptance becomes
  SUCCEEDED/one effect. Payment/custody/holds and compensation obligations remain.
- Revoked witness and new actual Simulator boot refuse unclaimed dispatch.
- Admin request/reconcile, same-key replay, changed-body/different-key conflicts,
  version/state errors, Customer ownership/read-only and Technician403, strict
  projection and request DTOs. Actual expiry returns422 without a new job/attempt/
  permit/redemption. No automatic certificate rebinding.

Windows venv `python.exe` redirects to another Python PID. The failed original
assertion compared that actual PID to the launcher PID. New controls use the
verified underlying interpreter with the existing workspace venv packages, retaining
strict PID equality and adding parent/executable assertions. No PID mismatch is
ignored. Owned test services are terminated normally; no database/schema/container/
volume/evidence cleanup is performed.

## Changes in this task

1. `services/backend/app/application/refund_processing.py`: only map
   REFUND_EVIDENCE_REQUIRED to frozen HTTP422, other conflicts remain409.
2. `tests/test_phase8b_b34_postgres.py`: scoped actual integration/API/process tests.
3. `docs/PHASE8B_B4_BACKEND_API_HANDOFF.md`: exact public API/DTO/roles/state/error handoff.
4. This result document.

Existing B4 routes/projection are reused; no unnecessary API rewrite. B2/B3 earlier
source/evidence remains apart from the explicit one-line error mapping. Source
hashes, preservation, secrets checks and Docker/schema inventories are in the new
`VERIFICATION.json` and `POSTGRES_DOCKER_AFTER.json` under the evidence root.

## Boundaries and next work

These are actual native PG/current Simulator-model tests with OS Backend/provider
process controls, not real hardware, Browser, independent-device OS or B5 full
race acceptance. Full805, S1/S2, unrelated suites and acceptance guards were not run.
Default activation remains off; no production or Frontend was enabled.

Fresh-proof continuation for an existing intent is still missing: a contract-valid
new readonly operation/three-source certificate and a fresh Admin-bound server
transaction selecting/redeeming that certificate for the same Refund, with explicit
source/fence/rollback/concurrency verification. Old timestamps/jobs/fences cannot be
renewed or rebound automatically. See the API handoff for the exact boundary.

B4 Frontend has stable contracts for independent development. B5/activation still
requires that continuation and remaining B1b/8B gates. No8C finalizer is implemented;
Refund success alone does not establish compensated closure.

S2 allocation remains4/8. Historical containers/volumes/networks retain identities
and state; their databases were not connected or used as mutation targets. S2/B2/B3
historical files and pending work, frozen contracts, `.env`, HEAD/index and Frontend
ref are preserved. No Git mutation or cleanup. Retain the new PostgreSQL/SQLite/
logs/XML as evidence.
