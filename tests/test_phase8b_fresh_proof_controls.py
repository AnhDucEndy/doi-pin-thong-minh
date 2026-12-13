"""Negative metadata boundaries only; positive proof is verified by native tests."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import insert

from test_phase8b_b3_worker import lab,rows,context
from app.application import refund_processing as p,no_delivery as nd
from app.application.identity import DomainError,utcnow
from app.domain.recovery import canonical_hash


@pytest.mark.parametrize('fault,code,status',[
    ('revoked','REFUND_EVIDENCE_REQUIRED',422),
    ('expired','REFUND_EVIDENCE_REQUIRED',422),
    ('hash','REFUND_EVIDENCE_REQUIRED',422),
    ('issuer','REFUND_EVIDENCE_REQUIRED',422),
    ('other_refund','REFUND_RESULT_MISMATCH',409),
    ('inflight_permission','REFUND_RETRY_NOT_AUTHORIZED',409),
    ('missing_child_locks','REFUND_EVIDENCE_REQUIRED',422),
])
def test_replacement_metadata_refuses_before_source_or_mutation(lab,monkeypatch,fault,code,status):
    # Deliberately incomplete modeled source: no scenario is authorized by it.
    certificate,operation,issuer,token=[uuid4() for _ in range(4)]
    payment=rows(lab,'payments')[0]['id'];now=utcnow();payload={}
    with lab.db.sessions.begin() as session:
        session.execute(insert(lab.db.table('refund_eligibility_certificates')).values(id=certificate,
            operation_id=operation,payment_id=payment,issued_by=None if fault=='issuer' else issuer,
            issuer_session_id=token,validated_at=now-timedelta(seconds=2),
            valid_until=now-timedelta(seconds=1) if fault=='expired' else now+timedelta(seconds=10),
            payload=payload,payload_hash='0'*64 if fault=='hash' else canonical_hash(payload)))
        if fault=='revoked':session.execute(insert(lab.db.table('refund_certificate_revocations')).values(id=uuid4(),certificate_id=certificate))
        if fault=='other_refund':session.execute(insert(lab.db.table('refund_certificate_redemptions')).values(
            certificate_id=certificate,refund_id=uuid4(),payment_id=payment,redeemed_at=now))
    before={name:rows(lab,name) for name in ('refunds','refund_certificate_redemptions','refund_attempts','outbox_messages','audit_events')}
    def no_source(*a,**kwargs):raise AssertionError('Invalid metadata reached physical-source approval')
    monkeypatch.setattr(nd,'operation',no_source)
    original=before['outbox_messages'][0]
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);ctx['case']['operation_id']=operation
        ctx['outboxes']=deepcopy(before['outbox_messages'])
        if fault=='inflight_permission':ctx['outboxes'].append({**original,'kind':'REFUND_PERMISSION','attempts':1,'delivered_at':None})
        if fault=='missing_child_locks':ctx['outboxes']=None
        with pytest.raises(DomainError) as error:p.refresh_eligibility(session,lab.db,ctx,
            {'user':{'id':lab.admin},'session':{'id':lab.sid}},original)
        assert (error.value.code,error.value.status)==(code,status)
    assert {name:rows(lab,name) for name in before}==before
