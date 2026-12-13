"""Modeled financial rows only; these tests do not establish physical closure."""
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.application.identity import DomainError
from app.domain.compensation import verified_refund
from app.domain.refund_protocol import fingerprint


@pytest.fixture
def facts():
    now = datetime.now(timezone.utc)
    swap = dict(id=uuid4(), version=3, amount_minor=9000, currency='VND', state='COMPENSATING')
    payment = dict(id=uuid4(), swap_id=swap['id'], version=4, amount_minor=9000, currency='VND',
                   state='SUCCEEDED', verified_at=now-timedelta(days=1), provider_reference='original-charge')
    refund = dict(id=uuid4(), payment_id=payment['id'], version=4, amount_minor=9000,
                  state='SUCCEEDED', verified_at=now-timedelta(seconds=1), provider_key=uuid4(),
                  provider_reference='one-refund')
    attempt = dict(id=uuid4(), refund_id=refund['id'], generation=0)
    value = dict(protocol_version='P8-REF-0.1', message_kind='ATTEMPT_RESULT', payment_id=str(payment['id']),
                 refund_id=str(refund['id']), provider_key=str(refund['provider_key']),
                 original_provider_reference=payment['provider_reference'], amount_minor=9000, currency='VND',
                 attempt_id=str(attempt['id']), generation=0, provider_reference=refund['provider_reference'],
                 result='SUCCEEDED', phase='FINAL', effect_count=1)
    receipt = dict(id=uuid4(), payment_id=payment['id'], refund_id=refund['id'], payload=value,
                   payload_hash=fingerprint(value), provider_event_id='refund-result:'+fingerprint(value),
                   processed_at=now-timedelta(seconds=1))
    return [swap, payment, refund, attempt, receipt], now


def test_verified_finances_are_not_closure_or_mutation(facts):
    rows, now = facts
    before = deepcopy(rows)
    result = verified_refund(*rows, decision_at=now)
    assert result.refund_id == rows[2]['id'] and result.generation == 0
    assert set(asdict(result)) == {'swap_id','payment_id','refund_id','attempt_id','receipt_id',
                                   'payment_version','refund_version','generation'}
    # Unresolved old obligation/holds are deliberately not represented as consent
    # to close. No closure flag, authority or effect capability is returned.
    assert rows == before and rows[0]['state'] == 'COMPENSATING'


@pytest.mark.parametrize('index,key,value', [
    (1,'state','UNKNOWN'), (2,'state','PENDING'), (2,'state','UNKNOWN'), (2,'state','FAILED'),
    (1,'verified_at',None), (2,'verified_at',None), (4,'processed_at',None),
    (1,'swap_id',uuid4()), (2,'payment_id',uuid4()), (3,'refund_id',uuid4()),
    (4,'payment_id',uuid4()), (4,'refund_id',uuid4()),
    (1,'amount_minor',8999), (2,'amount_minor',8999), (0,'amount_minor',True),
    (1,'currency','USD'), (0,'currency','USD'), (1,'provider_reference','other-charge'),
    (2,'provider_reference','other-refund'), (2,'provider_key',uuid4()),
    (3,'id',uuid4()), (3,'generation',1), (3,'generation',True), (2,'version',True),
    (4,'payload_hash','0'*64), (4,'provider_event_id','wrong-event'),
])
def test_invalid_financial_bindings_refuse_without_mutation(facts,index,key,value):
    rows, now = facts
    rows[index][key] = value
    before = deepcopy(rows)
    with pytest.raises(DomainError) as error:
        verified_refund(*rows, decision_at=now)
    assert error.value.status in (409,422)
    assert rows == before


@pytest.mark.parametrize('key,value', [('result','UNKNOWN'),('phase','PREPARED'),('effect_count',0),
                                      ('original_provider_reference','wrong'),('unexpected','field')])
def test_rehashed_invalid_provider_response_is_not_success(facts,key,value):
    rows, now = facts
    rows[4]['payload'][key] = value
    rows[4]['payload_hash'] = fingerprint(rows[4]['payload'])
    rows[4]['provider_event_id'] = 'refund-result:'+rows[4]['payload_hash']
    with pytest.raises(DomainError):
        verified_refund(*rows, decision_at=now)


def test_processed_versioned_callback_compatibility(facts):
    rows, now = facts
    value = rows[4]['payload']
    for key in ('message_kind','original_provider_reference','phase','effect_count'):
        value.pop(key)
    value['provider_event_id'] = 'authenticated-callback-event'
    rows[4].update(payload_hash=fingerprint(value),provider_event_id=value['provider_event_id'])
    assert verified_refund(*rows, decision_at=now).receipt_id == rows[4]['id']
    rows[4]['provider_event_id'] = 'different-inbox-event'
    with pytest.raises(DomainError):
        verified_refund(*rows, decision_at=now)


@pytest.mark.parametrize('index,key', [(1,'verified_at'),(2,'verified_at'),(4,'processed_at')])
def test_future_verification_not_accepted(facts,index,key):
    rows, now = facts
    rows[index][key] = now+timedelta(seconds=1)
    with pytest.raises(DomainError):
        verified_refund(*rows, decision_at=now)


def test_naive_decision_clock_refuses(facts):
    rows, now = facts
    with pytest.raises(DomainError):
        verified_refund(*rows, decision_at=now.replace(tzinfo=None))
