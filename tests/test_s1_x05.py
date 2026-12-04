"""Focused guards/oracles for remaining X05; all facts here are synthetic."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID,uuid4
import hashlib
import json

import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business.s1_x05 import SCENARIOS,scoped_route,successor_oracle,X05Slice
from tools.g6_business.s1_responses import validate_response
from tools.g6_business.s1_vertical import pending_source_pause
from tools.g6_business.s1_scope import body_hash


@pytest.mark.parametrize('status,code',[(409,'VERSION_CONFLICT'),(409,'QUIESCENCE_REQUIRED'),
    (409,'RECOVERY_OPERATION_EXPIRED'),(422,'REFUND_EVIDENCE_REQUIRED')])
def test_exact_refusal(status,code):
    validate_response('POST','/owned',status,{'code':code},(status,code))
    with pytest.raises(Denied):validate_response('POST','/owned',200,{'code':code},(status,code))
    with pytest.raises(Denied):validate_response('POST','/owned',status,{'code':'WRONG'},(status,code))


def test_no_arbitrary_error_success():
    with pytest.raises(Denied,match='X05_ERROR_ORACLE'):validate_response('POST','/owned',500,{'code':'ERROR'},(500,'ERROR'))


def test_pause_marker_is_exact_and_resumable(tmp_path):
    assert pending_source_pause(tmp_path) is None
    (tmp_path/'source-pause-001-ack.json').write_text('{}')
    assert pending_source_pause(tmp_path) is None
    (tmp_path/'source-pause-001.json').write_text('{}')
    assert pending_source_pause(tmp_path).name=='source-pause-001.json'
    (tmp_path/'source-pause-001-resume.json').write_text('{}')
    assert pending_source_pause(tmp_path) is None


@pytest.fixture
def scope(tmp_path):
    swap,customer,station,operation=map(str,(uuid4(),uuid4(),uuid4(),uuid4()))
    (tmp_path/'S1_EXECUTION_MANIFEST.json').write_text(json.dumps(dict(x05_index=6)))
    def query(statement,*args):
        text=statement.as_string()
        if 'SELECT customer_id,station_id' in text:return [(UUID(customer),UUID(station))]
        if 'SELECT swap_id FROM' in text:return [(UUID(swap),)]
        return [(UUID(swap),'a'*64,'0.3')]
    policy=SimpleNamespace(output=tmp_path,config=SimpleNamespace(schema='phase5_test_abcdef123456'),
        owned=lambda table,identity:(UUID(identity),),assignment=lambda *a:None,query=query)
    ref=dict(protocol_version='0.3',operation_id=operation,context_hash='a'*64,
        stage='NO_DELIVERY_INSPECTION',receipt_id=str(uuid4()),receipt_hash='b'*64)
    return policy,swap,customer,operation,ref


def test_customer_scope_and_receipt_shape(scope):
    p,swap,customer,op,ref=scope
    assert scoped_route(p,'POST','/v1/swaps/'+swap+'/recovery/confirmations',dict(**ref,confirm=True),[customer,'CUSTOMER',str(uuid4())])
    with pytest.raises(Denied,match='X05_CUSTOMER'):
        scoped_route(p,'POST','/v1/swaps/'+swap+'/recovery/confirmations',dict(**ref,confirm=True),[str(uuid4()),'CUSTOMER',str(uuid4())])


def test_technician_reference_and_closure_scope(scope):
    p,swap,c,op,ref=scope
    body=dict(protocol_version='0.3',expected_version=3,note='synthetic exact reference',
        statement=dict(**ref,kind='TECHNICIAN_ATTEST',actual_serial='S01-B002',observation='CONFIRM'))
    assert scoped_route(p,'POST','/v1/swaps/'+swap+'/recovery/evidence',body,[str(uuid4()),'TECHNICIAN',str(uuid4())])
    body['statement']['context_hash']='c'*64
    with pytest.raises(Denied,match='X05_OWNED_CONTEXT'):scoped_route(p,'POST','/v1/swaps/'+swap+'/recovery/evidence',body,[str(uuid4()),'TECHNICIAN',str(uuid4())])
    (p.output/'S1_EXECUTION_MANIFEST.json').write_text(json.dumps(dict(x05_index=8)))
    closure=dict(expected_version=3,note='forbidden scenario closure',statement=dict(kind='CLOSE_NO_EFFECT',operation_id=op,context_hash='a'*64))
    with pytest.raises(Denied,match='X05_CLOSURE_NEGATIVE_ONLY'):scoped_route(p,'POST','/v1/swaps/'+swap+'/recovery/evidence',closure,[str(uuid4()),'TECHNICIAN',str(uuid4())])


def test_admin_refund_only_allocated_orders(scope):
    p,*_=scope
    path='/v1/payments/'+str(uuid4())+'/refund';body=dict(expected_version=1,reason='synthetic')
    with pytest.raises(Denied,match='X05_ADMIN'):scoped_route(p,'POST',path,body,[str(uuid4()),'ADMIN',str(uuid4())])


@pytest.fixture
def facts():
    old,new,swap=map(str,(uuid4(),uuid4(),uuid4()));now=datetime.now(timezone.utc)
    before={n:[] for n in ('batteries','device_commands','refund_eligibility_certificates','refund_certificate_redemptions',
        'refund_certificate_revocations','refunds','refund_attempts','outbox_messages','recovery_attestations','devices',
        'recovery_closure_intents','recovery_closure_receipts','audit_events','idempotency_records')}
    before.update(recovery_cases=[dict(version=3,operation_id=old,old_pin_settled=False,new_pin_delivered='UNKNOWN',swap_id=swap)],
        swap_transactions=[dict(version=5,state='REVIEW_REQUIRED')],payments=[dict(state='SUCCEEDED')],
        resource_reservations=[dict(id=i,released_at=None) for i in range(3)],
        ledger_columns=dict(commands=['effects'],service_operations=['effects']),
        ledger=dict(commands=[[0]],service_operations=[[0]],recovery_action_ledger=[]),
        charges=[[0,0,0,0,0,0,0,'SUCCEEDED']],
        recovery_operations=[dict(id=old,cancelled_at=None,consumed_at=None,context_hash='a'*64,context={'immutable':True})])
    after=deepcopy(before);after['recovery_cases'][0].update(version=4,operation_id=new)
    after['recovery_operations'][0]['cancelled_at']=now
    after['recovery_operations'].append(dict(id=new,supersedes_id=old,base_case_version=3,base_swap_version=5,
        consumed_at=None,cancelled_at=None,created_at=now,expires_at=now+timedelta(seconds=120),
        context=dict(operation_id=new,predecessor_context_hash='a'*64)))
    actor= str(uuid4());key=uuid4();rid='synthetic-request';path='/v1/swaps/'+swap+'/recovery/evidence';winner=dict(operation=dict(operation_id=new))
    after['audit_events']=[dict(id=uuid4(),action='ND_SUCCESSOR_LINKED',actor_id=actor,correlation_id=swap,
        before_data={'case':deepcopy(before['recovery_cases'][0])},
        after_data={'case':deepcopy(after['recovery_cases'][0]),'references':{'operation_id':new}})]
    after['idempotency_records']=[dict(key=key,principal=actor,route='POST '+path,request_hash='b'*64,
        response_status=200,response_body_sha256=body_hash(winner))]
    self=object.__new__(X05Slice);self.predecessor=old
    self.requests={rid:dict(actor=[actor,'TECHNICIAN',str(uuid4())],key_hash=hashlib.sha256(str(key).encode()).hexdigest(),path=path,body_hash='b'*64)}
    return before,after,old,new,self,rid,winner


def test_exact_successor_and_request_oracles(facts):
    b,a,old,new,self,rid,winner=facts
    successor_oracle(b,a,old,new);self.check_failed_keys(b,a,[rid],winner)


@pytest.mark.parametrize('mutation',('oldcontext','ttl','version','hold','audit','extra_idem'))
def test_successor_partial_or_wrong_mutation_refused(facts,mutation):
    b,a,old,new,*_=facts
    if mutation=='oldcontext':a['recovery_operations'][0]['context']['immutable']=False
    if mutation=='ttl':a['recovery_operations'][1]['expires_at']+=timedelta(seconds=1)
    if mutation=='version':a['recovery_cases'][0]['version']+=1
    if mutation=='hold':a['resource_reservations'][0]['released_at']='unexpected'
    if mutation=='audit':a['audit_events'][0]['action']='WRONG'
    if mutation=='extra_idem':a['idempotency_records'].append(dict(key=uuid4()))
    with pytest.raises(Denied):successor_oracle(b,a,old,new)


def test_wrong_actor_cannot_pass_success_counts(facts):
    b,a,old,new,self,rid,winner=facts;a['audit_events'][0]['actor_id']=str(uuid4())
    with pytest.raises(Denied,match='X05_EXACT_AUDIT_CONTEXT'):self.check_failed_keys(b,a,[rid],winner)


def add_idem(self,before,after,rid,status,response,role,path='/v1/owned/exact'):
    actor=str(uuid4());key=uuid4()
    self.requests[rid]=dict(actor=[actor,role,str(uuid4())],path=path,body_hash='d'*64,key_hash=hashlib.sha256(str(key).encode()).hexdigest())
    after['idempotency_records']=deepcopy(before['idempotency_records'])+[dict(principal=actor,route='POST '+path,key=key,
        request_hash='d'*64,response_status=status,response_body_sha256=body_hash(response))]
    if status==202 and path.endswith('/refund'):
        from tools.g6_business.s1_responses import refund_public_projection
        after['idempotency_records'][-1].update(response_public_body_sha256=body_hash(refund_public_projection(response)),response_projection_source_sha256=body_hash(response))


@pytest.fixture
def certified(facts):
    b,_,old,new,self,*_=facts;b=deepcopy(b);now=datetime.now(timezone.utc)
    self.context={'expires_at':(now+timedelta(seconds=120)).isoformat()};self.requests={}
    proofs=[]
    for kind in ('SIMULATOR','TECHNICIAN','CUSTOMER'):
        proofs.append(dict(id=uuid4(),source_kind=kind,actor_user_id=uuid4(),payload_hash='a'*64,
            payload=dict(auth_session_id=str(uuid4()))))
    b['recovery_attestations']=proofs;a=deepcopy(b)
    a['recovery_cases'][0].update(version=4,new_pin_delivered='NO')
    cert=dict(id=uuid4(),operation_id=UUID(old),validated_at=now,valid_until=now+timedelta(seconds=14),
        receipt_id=proofs[0]['id'],technician_attestation_id=proofs[1]['id'],customer_attestation_id=proofs[2]['id'],
        issued_by=proofs[1]['actor_user_id'],issuer_session_id=UUID(proofs[1]['payload']['auth_session_id']),
        payload=dict(receipt_hash=proofs[0]['payload_hash'],case_version=4))
    from app.domain.recovery import canonical_hash
    cert['payload_hash']=canonical_hash(cert['payload']);a['refund_eligibility_certificates']=[cert]
    a['audit_events']=[dict(id=uuid4(),action='ND_CERTIFICATE_ISSUED',before_data={'case':{'version':3}},
        after_data={'case':{'version':4},'references':{'certificate_id':str(cert['id'])}})]
    self.decide_request='cert-request';self.decide_response={'certificate':str(cert['id'])}
    add_idem(self,b,a,self.decide_request,200,self.decide_response,'TECHNICIAN')
    return self,b,a


def test_certificate_exact_witness_audit_and_idem(certified):
    self,b,a=certified;self.check_certificate(b,a)
    a['refund_eligibility_certificates'][0]['receipt_id']=uuid4()
    with pytest.raises(Denied,match='X05_CERT_WITNESS_BINDING'):self.check_certificate(b,a)


@pytest.fixture
def redeemed(certified):
    self,_,b=certified;b=deepcopy(b);payment=uuid4();refund=uuid4();attempt=uuid4();provider=uuid4();cert=b['refund_eligibility_certificates'][0]
    b['payments'][0].update(id=payment,amount_minor=9000,provider_reference='synthetic-charge')
    a=deepcopy(b);a['swap_transactions'][0].update(version=6,state='COMPENSATING')
    a['refunds']=[dict(id=refund,payment_id=payment,amount_minor=9000,provider_key=provider,state='REQUESTED')]
    a['refund_attempts']=[dict(id=attempt,refund_id=refund,generation=0,permit_id=None)]
    a['refund_certificate_redemptions']=[dict(certificate_id=cert['id'],refund_id=refund,payment_id=payment)]
    a['outbox_messages']=[dict(kind='REFUND',aggregate_id=refund,attempts=0,delivered_at=None,payload=dict(
        command=dict(provider_key=str(provider),original_provider_reference='synthetic-charge',payment_id=str(payment),
            refund_id=str(refund),attempt_id=str(attempt),amount_minor=9000,generation=0,currency='VND'),
        eligibility={'certificate_id':str(cert['id'])}))]
    refs=dict(certificate_id=str(cert['id']),refund_id=str(refund))
    a['audit_events']+= [dict(id=uuid4(),action='REFUND_REQUEST_CREATED',aggregate_id=refund,
        before_data={'refund':None,'recovery_snapshot':{'case':{'version':4}}},
        after_data={'refund':{'id':str(refund),'charge_state':'SUCCEEDED'},'recovery_snapshot':{'case':{'version':4}},'references':refs}),
        dict(id=uuid4(),action='ND_CERTIFICATE_REDEEMED',before_data={'case':{'version':4}},after_data={'case':{'version':4},'references':refs})]
    self.redemption_request='refund-request';self.redemption_response=dict(id=str(refund),payment_id=str(payment),requested_by=str(uuid4()),
        provider_key=str(provider),provider_reference=None,state='REQUESTED',amount_minor=9000,verified_at=None,reason='synthetic',version=1,created_at=datetime.now(timezone.utc).isoformat())
    add_idem(self,b,a,self.redemption_request,202,self.redemption_response,'ADMIN',path='/v1/payments/'+str(payment)+'/refund')
    return self,b,a


def test_redemption_exact_links_and_inert_outbox(redeemed):
    self,b,a=redeemed;self.check_redemption(b,a)


@pytest.mark.parametrize('mutation',('amount','attempt','outbox','audit','idem'))
def test_redemption_wrong_state_never_passes_counts(redeemed,mutation):
    self,b,a=redeemed
    if mutation=='amount':a['refunds'][0]['amount_minor']=8000
    if mutation=='attempt':a['refund_attempts'][0]['permit_id']=uuid4()
    if mutation=='outbox':a['outbox_messages'][0]['delivered_at']='unexpected'
    if mutation=='audit':a['audit_events'][-1]['after_data']['references']['certificate_id']=str(uuid4())
    if mutation=='idem':a['idempotency_records'][-1]['principal']=uuid4()
    with pytest.raises(Denied):self.check_redemption(b,a)


@pytest.fixture
def ordered(tmp_path):
    self=object.__new__(X05Slice);self.index=7;self.output=tmp_path
    self.procs={'api0':SimpleNamespace(pid=11),'api1':SimpleNamespace(pid=12)}
    ids=['held','successor','refusal'];events=[]
    for pos,rid in enumerate(ids):
        values=dict(request_id=rid,pid=11 if pos==0 else 12,pg_pid=301+pos,transaction=401+pos)
        events.extend([{**values,'event':'request_transaction'},{**values,'event':'x05_lock_acquired','case_version':5 if pos<2 else 6},
            {**values,'event':'x05_transaction_end','outcome':'after_commit' if pos==1 else 'after_rollback'}])
    self.s=SimpleNamespace(events=lambda proc:[v for v in events if v['pid']==proc.pid])
    (tmp_path/'X05_BARRIER.json').write_text(json.dumps(dict(request_id='held',pid=11,pg_pid=301)))
    locks=[dict(pid=302,blockers=[301]),dict(pid=303,blockers=[301,302])]
    return self,ids,events,locks


def test_three_actual_links_and_successor_before_refusal(ordered):
    self,ids,_,locks=ordered;self.check_transaction_order(ids,locks)


@pytest.mark.parametrize('mutation',('queue','case','missing_end','same_pg'))
def test_timing_or_http_alone_never_proves_order(ordered,mutation):
    self,ids,events,locks=ordered
    if mutation=='queue':locks[1]['blockers']=[301]
    if mutation=='case':next(v for v in events if v['event']=='x05_lock_acquired' and v['request_id']=='refusal')['case_version']=5
    if mutation=='missing_end':events[:]=[v for v in events if not(v['event']=='x05_transaction_end' and v['request_id']=='refusal')]
    if mutation=='same_pg':next(v for v in events if v['event']=='request_transaction' and v['request_id']=='refusal')['pg_pid']=302
    with pytest.raises(Denied):self.check_transaction_order(ids,locks)
