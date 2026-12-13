"""Financial prerequisite for future compensation; never closure authority.

Inputs must be trusted, consistently read Backend rows, not client DTOs. This
function deliberately has no session, writes, provider calls or physical proof
boolean. A valid result says nothing about old-pin settlement, current custody,
resource holds, witness authority or terminal fence release. Those need the
separately approved 8C path before a finalizer may use this prerequisite.
"""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.application.identity import DomainError
from app.domain.refund_protocol import checked, fingerprint


@dataclass(frozen=True)
class RefundFinancialEvidence:
    swap_id: UUID
    payment_id: UUID
    refund_id: UUID
    attempt_id: UUID
    receipt_id: UUID
    payment_version: int
    refund_version: int
    generation: int


def verified_refund(swap, payment, refund, attempt, receipt, *, decision_at):
    """Validate persisted SUCCEEDED truth and its exact processed receipt.

    Financial proof does not expire at the physical proof's 15s deadline. A
    future finalizer must re-read/revalidate these bindings under its approved
    locks, alongside independent *current* physical/authority/fence checks.
    Missing/mismatched facts fail closed with existing errors, without changing
    Payment/Refund truth or permitting another financial request.
    """
    def refuse():
        raise DomainError(409, 'REFUND_RESULT_MISMATCH')

    def timestamp(value):
        return (isinstance(value, datetime) and value.utcoffset() is not None
                and value <= decision_at)

    if not isinstance(decision_at, datetime) or decision_at.utcoffset() is None:
        refuse()
    for row in (swap, payment, refund, attempt, receipt):
        if not isinstance(row.get('id'), UUID):
            refuse()
    for row in (swap, payment, refund):
        if type(row.get('version')) is not int or row['version'] < 1:
            refuse()
    if (payment.get('state') != 'SUCCEEDED' or refund.get('state') != 'SUCCEEDED'
            or not timestamp(payment.get('verified_at')) or not timestamp(refund.get('verified_at'))
            or not timestamp(receipt.get('processed_at'))
            or payment.get('swap_id') != swap['id'] or refund.get('payment_id') != payment['id']
            or attempt.get('refund_id') != refund['id']
            or type(attempt.get('generation')) is not int or attempt['generation'] < 0
            or not isinstance(refund.get('provider_key'), UUID)
            or not isinstance(payment.get('provider_reference'), str) or not payment['provider_reference']
            or not isinstance(refund.get('provider_reference'), str) or not refund['provider_reference']
            or receipt.get('payment_id') != payment['id'] or receipt.get('refund_id') != refund['id']):
        refuse()
    amounts = [row.get('amount_minor') for row in (swap, payment, refund)]
    if (any(type(amount) is not int or amount <= 0 for amount in amounts)
            or len(set(amounts)) != 1 or swap.get('currency') != 'VND' or payment.get('currency') != 'VND'):
        refuse()
    value = receipt.get('payload')
    if not isinstance(value, dict):
        refuse()
    callback = 'provider_event_id' in value
    checked('RefundCallback' if callback else 'ProviderResponse', value)
    if receipt.get('payload_hash') != fingerprint(value) or value.get('result') != 'SUCCEEDED':
        refuse()
    expected = dict(payment_id=str(payment['id']), refund_id=str(refund['id']),
                    provider_key=str(refund['provider_key']), provider_reference=refund['provider_reference'],
                    amount_minor=refund['amount_minor'], currency=payment['currency'],
                    attempt_id=str(attempt['id']), generation=attempt['generation'])
    if any(value.get(key) != required for key, required in expected.items()):
        refuse()
    if callback:
        if (not value['provider_event_id'] or receipt.get('provider_event_id') != value['provider_event_id']):
            refuse()
    elif (value.get('original_provider_reference') != payment['provider_reference']
          or value.get('message_kind') != 'ATTEMPT_RESULT' or value.get('phase') != 'FINAL'
          or value.get('effect_count') != 1
          or receipt.get('provider_event_id') != 'refund-result:' + fingerprint(value)):
        refuse()
    return RefundFinancialEvidence(swap['id'], payment['id'], refund['id'], attempt['id'],
                                   receipt['id'], payment['version'], refund['version'], attempt['generation'])
