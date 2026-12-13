# P8-COMP-0.1 · Finalize compensation · 2026-12-12

Development overlay for QD-8C-01…04, GD2 invariant 8, AD-04b and SM-03b.
P8-REC-0.3 and P8-REF-0.1 remain unchanged. The isolated Backend needs
both enable_refund_development and enable_compensation_development explicitly
enabled and revision 0012_compensation. Both switches default off. The
historical OpenAPI is not the UI authority for these additive branches.

## Frontend handoff

Use UserBearer and a new UUID Idempotency-Key for each distinct POST intention.
After response loss replay the exact same payload and key as the same user.
Replays recheck user authority. Refresh the view after a replay or a version
conflict. Never auto-confirm or automatically issue a different operation.

Let R be /v1/swaps/{swap_id}/recovery. All POST bodies below include
`protocol_version: "P8-COMP-0.1"`. No extra fields.

* V = expected_version (Recovery case), swap_version and refund_version,
  all positive integers. GET R (scoped Technician or Admin) exposes
  compensation_versions before begin when COMPENSATING and Refund SUCCEEDED.
  Once begun use version as expected_version and the two named versions from
  the 8C view. Refresh after every write including device and Customer writes.
* L = operation_id (UUID) and context_hash. The operation is immutable.
  H = L plus receipt_id, receipt_hash and confirm (strict boolean).
  Never copy an earlier receipt into a later step.

| Method and path | Actor | Additional JSON fields | Success |
|---|---|---|---|
| POST R/evidence | Assigned Technician | V, action BEGIN_OLD_POSSESSION or BEGIN_OLD_RETURN | 200 view |
| POST R/evidence | Same Technician | H, expected_version, action ATTEST_OLD_POSSESSION | 200 view |
| POST R/confirmations | Owning Customer | H | 201 id, operation_id, accepted, confirmed |
| POST R/evidence | Same Technician | V, L, action AUTHORIZE_OLD_RETURN | 200 view |
| POST R/settle | Same Technician | V, L, action FINALIZE_COMPENSATION, nonempty resolution_note | 200 view |

The 8C view contains L, case_id, swap_id, versions, state (case), expires_at,
returning, old_serial, old_pin_settled, new_pin_delivered and proofs with id,
source_kind, payload_hash, confirmed and observed_at. Technician uses the id
and payload_hash of SIMULATOR or POST_SIMULATOR. GET /v1/swaps/{swap_id}
provides the owner compensation_confirmation with L, protocol_version, old_serial,
stage, receipt_id, receipt_hash, confirmed and closed. Only offer a decision
when a receipt exists, confirmed is null and closed is false. PRE confirms
custody in the return slot and the original presenter. POST confirms completed
return to the owner. POSSESSION confirms uninterrupted owner possession.
Accepted records a statement even if confirm is false. A rejection blocks settlement.
401/403 require valid authority, 409 requires state reconciliation, 422 indicates
invalid or insufficient inputs. No terminal success from an ACK alone.

## Device and state transitions

Device authentication uses X-Device-Key on GET /v1/device/recovery-tasks and
POST /v1/device/recovery-observations (202). Only explicit Simulator service
actions may perform tasks. Keep the same live boot and durable SQLite ledger.
An operation lasts 120 seconds. All decision evidence including PRE must remain
fresh within 15 seconds. A new epoch, expired evidence, missing source,
contradiction or revoked witness blocks progress. No automatic renewal.

1. Require COMPENSATING, NO new delivery, verified_refund against the processed
   latest attempt, original paid charge, redeemed non-revoked certificate,
   matching active 0.3 fence and current protected resources. Bind operation
   to the case, swap, Refund, device boot, ledger, fence generation and hashes.
2. COMPENSATION_INSPECT reuses current no-delivery history validation. For
   never accepted require external model position, correct owner and empty
   return slot. Seal denials with zero physical effects. Collect Technician
   and Customer attestations against this exact receipt.
3. For previously accepted require historical acceptance, exact battery in the
   return slot and matching presenter. Collect PRE attestations. Authorize
   only after revalidation. COMPENSATION_RETURN rechecks the live task and
   Technician. Only this old slot and owner mapping can change. Commit the
   model change and POST receipt in one SQLite transaction. Replaying the
   same task returns its receipt. Preserve the PRE no-delivery prefix, check
   POST sequence, epoch, authorization and empty slot, then collect both POST
   attestations. Never unlock supply or infer a new delivery.
4. Lock station, participants and resources, Payment, Refund and witness
   sessions. Revalidate identities, versions, current evidence and sealed
   denials. Begin and each new nonterminal proof increment case version once.
   Settlement increments case and swap once, sets RESOLVED, old_pin_settled,
   NO and CLOSED_COMPENSATED, projects old custody if returned, releases
   exactly three holds and records terminal hash, audit and idempotency
   together. Payment and Refund stay SUCCEEDED. No financial dispatch.
   A failed transaction keeps holds and cannot undo a prior physical effect.
5. Permanent denials precede settlement. The device checks the committed
   COMPENSATION_COMMITTED payload against its immutable receipt and active
   epoch before closing the local fence. Backend keeps blocking until the
   matching TERMINAL_ACK passes final hash, version, boot and sequence checks.
   Keep predecessor history and permanent command/swap denials after retirement.

Audit actions are COMPENSATION_PROOF_STARTED, COMPENSATION_INSPECTION_ACCEPTED,
COMPENSATION_HUMAN_ATTESTED, COMPENSATION_RETURN_AUTHORIZED,
COMPENSATION_FINALIZED and COMPENSATION_TERMINAL_ACK. Runtime has SELECT/INSERT
on the three new append-only tables. One operation per swap. No automatic
successor, stale-ACK replacement, ledger upgrade or post-effect recovery is
authorized here. Preserve evidence for manual review when blocked.
