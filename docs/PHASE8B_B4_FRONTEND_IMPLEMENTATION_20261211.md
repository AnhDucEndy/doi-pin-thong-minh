# Phase8B B4 — Frontend Refund independent checkpoint — 11/12/2026

## Scope and contract

Implemented on `codex/step9-independent-frontend`, HEAD `11c1849dd2f0baba0f780a304112a0389315cc80`. Existing F9.1–F9.5 architecture, dependencies and lockfile retained. Contract source: `C:/Users/anhdu/Documents/ChatGPT/KTPM Hệ thống đổi pin thông minh/docs/PHASE8B_B4_BACKEND_API_HANDOFF.md`, read-only. Backend changes are not merged into this Frontend branch.

Admin Recovery now loads the selected swap's Payment and Refund projection. Admin can explicitly request a Refund or reconcile the same existing Refund, after entering a public reason and confirming. Request binds Payment.version; reconciliation binds Refund.version. Both use the existing memory-only mutation journal and UUID Idempotency-Key. Pending and ambiguous submissions prevent duplicate mutation; all outcomes trigger a server read, never an automatic financial retry. A confirmed existing Refund permits a separate explicit reconciliation decision; an uncertain reconciliation for the same version remains blocked.

Customer Payment in the existing active/history detail displays read-only Refund amount, status, public reason, reference and timestamps. Currency comes from Payment because RefundView has no currency field. No fixed amount, client eligibility calculation, certificate fields or financial action for Customer/Technician. The provider intent key is not displayed. UNKNOWN is not failure; 404 means no recorded Refund. SUCCEEDED does not imply completed swap, custody transfer, released holds or compensated closure.

## Exact B4 files

- `apps/web/src/Refund.tsx` — shared public projection, gated Admin forms and exact DTO builder.
- `apps/web/src/Recovery.tsx` — integration into existing Admin Recovery only.
- `apps/web/src/Payment.tsx` — Customer read-only integration.
- `apps/web/src/api.ts` — Vietnamese messages for documented Refund/evidence/configuration errors.
- `apps/web/tests/recovery.test.mjs` — exact DTO/version controls and Technician exclusion; existing Recovery regression retained.
- `apps/web/e2e-customer/fixtures.ts` — explicit absent-Refund GET fixture for old Customer scenarios.
- `apps/web/e2e-refund/refund.spec.ts` — focused synthetic API fixtures using existing role helpers.
- `apps/web/playwright.refund.config.ts` — existing Playwright/Edge framework, isolated loopback Vite5183, no retries.
- `docs/PHASE8B_B4_FRONTEND_IMPLEMENTATION_20261211.md` and `docs/IMPLEMENTATION_STATUS.md` — incremental evidence only.

Historical untracked F9 reports/commit list were preserved. No Backend, frozen contract, dependency or lockfile changes; no Git stage/commit/push/merge/reset/stash or cleanup.

## Actual verification

Commands ran from `apps/web` with portable Node24.22.3/npm11.19.1 on PATH. No dependency preparation repeated.

| Verification | Actual result |
| --- | --- |
| `npm run build` (`tsc --noEmit && vite build`), final source | PASS, exit0;104 modules; Vite1.68s |
| `node --test tests/*.test.mjs` | PASS77/77;0 failed/skipped; includes existing Recovery/auth/session/mutation controls |
| Refund `playwright.refund.config.ts` | PASS11/11;0 unexpected/flaky/skipped;16.3s |
| Existing Auth fixtures | PASS7/7 |
| Existing Customer fixtures | PASS9/9 |
| Existing Admin fixtures | PASS12/12 |
| Existing Technician fixtures | PASS16/16 |
| `git diff --check` | PASS |

Focused Browser checks: explicit confirmation/cancel, request and reconciliation versions, UUID key, UNKNOWN/FAILED reconciliation,403/409/422, lost-response timeout and blocked duplicate, all five public Refund states, public reference/amount, hidden intent key, Customer read-only/ownership denial, and no fabricated swap completion. Technician absence is directly checked by Node rendering without an API request. Existing role Browser suites retain mobile/tablet/accessibility and session/navigation regression controls; no separate Refund-specific visual acceptance claim.

Browser APIs are intercepted by synthetic fixtures and fail closed with403 for unknown paths; they never forward real API traffic. No screenshots were generated for this increment. Evidence JSON:

- `apps/web/.cache/b4-refund/verified/results.json`
- `apps/web/.cache/b4-regression/auth/results.json`
- `apps/web/.cache/b4-regression/customer/results.json`
- `apps/web/.cache/b4-regression/admin/results.json`
- `apps/web/.cache/b4-regression/technician/results.json`

Execution corrections: an initial npm invocation from repository root failed because package.json is in apps/web; it was corrected. Initial Refund config inherited Auth testMatch and found no tests; explicit Refund testMatch fixed it. Neither failed invocation is counted as a passing verification. Role regressions ran before the final Refund-only mutation-operation identity refinement; focused11, Node77 and build passed after that refinement.

## API limitations and live obligations

- Exact endpoints only: GET/POST `/v1/payments/{payment_id}/refund`; POST `/v1/refunds/{refund_id}/reconcile`. No retry endpoint. FAILED permits only a fresh explicit reconciliation for the same Refund, subject to Backend authority/proof/permit. UNKNOWN reconciliation remains query-only.
- HTTP202 is accepted durable work, not a completed financial result. There is no client-set amount, currency, eligibility, certificate, proof timestamp, permit or authority. No provider credentials/activation headers are used.
- Activation remains default-off. Backend eligibility, three-source evidence, quiescence and permanent fences remain authoritative. A visible form does not assert eligibility or retry permission.
- The handoff explicitly leaves replacement-certificate selection/redemption and job binding for the same Refund under fresh Admin reconciliation unimplemented. B5/activation remain blocked by that continuation and remaining B1b/8B obligations. No workaround or Recovery0.3/8C expansion was implemented here.
- Live Backend/IoT/BMS/provider integration, actual Refund dispatch, PostgreSQL, Backend805, S1/S2 and live Recovery Browser: NOT RUN. Fixture/build success is independent Frontend evidence, not B1b/MVP/production acceptance.
- When Backend is reviewed/merged later, verify exact registered routes, RBAC/ownership, error payloads, default-off behavior, versions/idempotency and fresh-proof continuation on a newly authorized isolated target. Do not use retained targets.

`apps/web/dist` and test transpilation caches can be regenerated; Browser evidence/artifacts should be retained for review. Nothing was cleaned. STOP after B4 Frontend implementation and independent verification.
