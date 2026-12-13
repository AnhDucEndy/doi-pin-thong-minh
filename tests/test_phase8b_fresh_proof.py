"""Fresh Admin continuation, real PG/Simulator/API/B2; natural TTL120s only.

Standalone --noconftest, reuse the admitted B3 fixture. Old schemas are never
mutation targets. Fault injection changes read-boundary objects only; positive
physical facts always originate in the actual Simulator/API proof path.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from uuid import UUID,uuid4

import httpx
import pytest
from sqlalchemy import select

from test_phase8b_b34_postgres import case,intent,read,protected_unchanged,financial_effects
from test_phase1 import headers
from test_phase8b_b1b_no_delivery import inspect,reference
from test_phase8b_b1b_certificate import decide
from app.application import refund_processing as p
from app.application.identity import DomainError,utcnow
from app.domain.recovery import canonical_hash
from app.workers import refund as worker


def record(case,stage,**facts):
    with (case.path/'continuation.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps({'stage':stage,'observed_at':utcnow().isoformat(),**facts},default=str)+'\n')
        f.flush()


def stable_identity(refund):
    return {k:refund[k] for k in ('id','payment_id','provider_key','provider_reference','amount_minor',
        'requested_by','reason','created_at')}


def financial_counts(case):
    return {name:len(read(case,name)) for name in ('refunds','refund_attempts','refund_certificate_redemptions',
        'refund_retry_permissions','refund_permit_redemptions','outbox_messages','audit_events')}


def original_facts(case):
    cert=read(case,'refund_eligibility_certificates')[0]
    red=read(case,'refund_certificate_redemptions')[0]
    job=next(row for row in read(case,'outbox_messages') if row['id']==case.job)
    return dict(certificate=cert,redemption=red,job=job,
        denials={tuple(row) for row in case.sim.conn.execute('SELECT kind,identity,operation_id FROM nd_denials')})


def expire_operation_naturally(case,*,unclaimed=False):
    operation=next(row for row in read(case,'recovery_operations') if row['id']==UUID(case.refund_operation))
    cert=next(row for row in read(case,'refund_eligibility_certificates') if row['operation_id']==operation['id'])
    assert (operation['expires_at']-operation['created_at']).total_seconds()==120
    record(case,'WAIT_NATURAL_TTL120',operation_id=operation['id'],expires_at=operation['expires_at'])
    start=time.monotonic();next_cycle=start;next_report=start+30;expired_checked=False
    while utcnow()<operation['expires_at']:
        assert time.monotonic()-start<125,'Bounded natural operation expiry failed'
        if time.monotonic()>=next_cycle:
            case.sim.cycle()  # Official current heartbeat/telemetry, never renew old proof.
            next_cycle=time.monotonic()+4
        if unclaimed and not expired_checked and utcnow()>=cert['valid_until']:
            before=financial_counts(case)
            with pytest.raises(DomainError) as error:worker.tick(case.db,development=True,settings=case.settings)
            assert (error.value.status,error.value.code)==(422,'REFUND_EVIDENCE_REQUIRED')
            assert financial_counts(case)==before and financial_effects(case)==0
            expired_checked=True;record(case,'EXPIRED_CERTIFICATE_REFUSED_NO_CLAIM')
        if time.monotonic()>=next_report:
            record(case,'WAIT_OBSERVED',elapsed_seconds=time.monotonic()-start);next_report+=30
        threading.Event().wait(.2)
    case.sim.cycle()
    if unclaimed:assert expired_checked
    record(case,'OPERATION_EXPIRED_NATURALLY',operation_id=operation['id'])


def fresh_certificate(case):
    url='/v1/swaps/'+str(case.swap['id'])+'/recovery'
    before=case.client.get(url,headers=case.tech).json()
    old_id=before['operation']['operation_id']
    response=case.client.post(url+'/evidence',headers=headers(case.tech),json={
        'protocol_version':'0.3','expected_version':before['version'],'note':'New actual readonly continuation',
        'statement':{'kind':'BEGIN_OPERATION','purpose':'VERIFY_NO_DELIVERY','predecessor_id':old_id}})
    assert response.status_code==200,response.json().get('code')
    _,packet,receipt=inspect(case.client,case.environment,case.sim)
    current=case.client.get(url,headers=case.tech).json();ref=reference(current,receipt)
    response=case.client.post(url+'/evidence',headers=headers(case.tech),json={
        'protocol_version':'0.3','expected_version':current['version'],'note':'Fresh Technician current model statement',
        'statement':{**ref,'kind':'TECHNICIAN_ATTEST','actual_serial':packet['actual_serial'],'observation':'CONFIRM'}})
    assert response.status_code==200,response.json().get('code')
    response=case.client.post(url+'/confirmations',headers=headers(case.customer),json={**ref,'confirm':True})
    assert response.status_code==201,response.json().get('code')
    response,_,_=decide(case.client,case.swap,case.tech,ref)
    assert response.status_code==200,response.json().get('code')
    cert=response.json()['certificate']
    assert cert['operation_id']!=old_id and cert['new_pin_delivered']=='NO'
    record(case,'FRESH_THREE_SOURCE_CERTIFICATE',certificate_id=cert['certificate_id'],operation_id=cert['operation_id'])
    return cert


def start(case):
    intent(case)
    case.refund_operation=str(read(case,'refund_eligibility_certificates')[0]['operation_id'])
    return original_facts(case)


def reconcile(case,*,key=None,version=None,actor=None):
    refund=read(case,'refunds')[0]
    return case.client.post('/v1/refunds/'+str(refund['id'])+'/reconcile',headers=headers(actor or case.auth('admin'),key),json={
        'expected_version':refund['version'] if version is None else version,'reason':'Explicit fresh Admin continuation'})


def assert_history(case,old):
    assert next(row for row in read(case,'refund_eligibility_certificates') if row['id']==old['certificate']['id'])==old['certificate']
    assert next(row for row in read(case,'refund_certificate_redemptions') if row['certificate_id']==old['redemption']['certificate_id'])==old['redemption']
    current=next(row for row in read(case,'outbox_messages') if row['id']==old['job']['id'])
    for name in ('payload','dedup_key','created_at'):assert current[name]==old['job'][name],name
    if old['job']['attempts']==0:
        assert current['attempts']==0 and current['next_attempt_at']==old['job']['next_attempt_at']
    else:
        assert current['attempts']>=old['job']['attempts']  # Existing query-only recovery scheduling.
    denials={tuple(row) for row in case.sim.conn.execute('SELECT kind,identity,operation_id FROM nd_denials')}
    assert old['denials'].issubset(denials)
    assert case.sim.conn.execute("SELECT count(*) FROM recovery_station_fence WHERE state='ACTIVE'").fetchone()[0]==1
    for table in ('commands','service_operations'):
        assert case.sim.conn.execute('SELECT coalesce(sum(effects),0) FROM '+table).fetchone()[0]==0
    assert len(read(case,'refunds'))==1
    protected_unchanged(case)


def restart_mock(case,scenario):
    old=case.processes[-1];old.terminate();old.wait(timeout=10)
    argv=list(case.provider_command);argv[-1]=scenario
    with (case.path/('provider_'+scenario+'.stdout')).open('xb') as out,(case.path/('provider_'+scenario+'.stderr')).open('xb') as err:
        process=subprocess.Popen(argv,env=case.provider_environment,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
    case.processes.append(process);deadline=time.monotonic()+10
    while True:
        assert process.poll() is None
        try:
            with httpx.Client(timeout=.5,trust_env=False) as http:response=http.get(case.provider_url+'/mock/v1/charges/'+str(uuid4()))
            if response.status_code==401:break
        except httpx.HTTPError:pass
        assert time.monotonic()<deadline;threading.Event().wait(.02)
    record(case,'OWNED_MOCK_RESTART',old_pid=old.pid,pid=process.pid,scenario=scenario,same_ledger=True)


def test_native_requested_fresh_continuation_atomic_concurrent(case,monkeypatch):
    old=start(case);identity=stable_identity(read(case,'refunds')[0]);initial_version=read(case,'refunds')[0]['version']
    assert reconcile(case).status_code==409  # No generic REQUESTED resend.
    expire_operation_naturally(case,unclaimed=True);cert=fresh_certificate(case)
    counts=financial_counts(case)
    assert reconcile(case,version=initial_version+1).status_code==409
    assert reconcile(case,actor=case.customer).status_code==403
    admin=case.auth('admin');assert case.client.post('/v1/auth/logout',headers=headers(admin)).status_code==200
    assert reconcile(case,actor=admin).status_code==401
    case.auth_cache.pop('admin');case.auth('admin')
    counts=financial_counts(case)
    original=p.assets.get_row
    for fault in ('payment','context','fence'):
        def changed(session,db,table,identity,**kwargs):
            row=original(session,db,table,identity,**kwargs)
            if table=='refund_eligibility_certificates' and str(identity)==cert['certificate_id']:
                row=deepcopy(dict(row))
                if fault=='payment':row['payment_id']=uuid4()
                else:
                    row['payload']['context_hash' if fault=='context' else 'fence_generation']='0'*64 if fault=='context' else row['payload']['fence_generation']+1
                    row['payload_hash']=canonical_hash(row['payload'])
            return row
        with monkeypatch.context() as patch:
            patch.setattr(p.assets,'get_row',changed)
            assert reconcile(case).status_code==422
        assert financial_counts(case)==counts
    # Inject only an audit-storage failure; actual prior writes must roll back.
    with monkeypatch.context() as patch:
        def unavailable(*args,**kwargs):raise RuntimeError('FRESH_AUDIT_FAILURE')
        patch.setattr(p.refund_audit,'record',unavailable)
        with pytest.raises(RuntimeError,match='FRESH_AUDIT_FAILURE'):reconcile(case)
    assert financial_counts(case)==counts
    assert read(case,'refunds')[0]['version']==initial_version
    keys=[uuid4(),uuid4()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda key:reconcile(case,key=key,version=initial_version),keys))
    assert sorted(r.status_code for r in responses)==[202,409]
    winner=next(i for i,r in enumerate(responses) if r.status_code==202)
    refreshed=responses[winner].json();assert refreshed['state']=='REQUESTED' and refreshed['version']==initial_version+1
    assert reconcile(case,key=keys[winner],version=initial_version).json()==refreshed
    assert stable_identity(read(case,'refunds')[0])==identity
    assert len(read(case,'refund_certificate_redemptions'))==2 and len(read(case,'refund_attempts'))==1
    assert not read(case,'refund_retry_permissions')
    assert next(row for row in read(case,'outbox_messages') if row['id']==case.job)['delivered_at'] is not None
    worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='SUCCEEDED' and financial_effects(case)==1
    assert len(read(case,'refund_attempts'))==1
    assert_history(case,old)
    record(case,'REQUESTED_CONTINUATION_VERIFIED',same_attempt=True,financial_effects=1)


def test_native_prepared_unknown_fresh_proof_is_query_only(case):
    start(case);restart_mock(case,'timeout');worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='UNKNOWN' and financial_effects(case)==0
    old=original_facts(case);identity=stable_identity(read(case,'refunds')[0]);version=read(case,'refunds')[0]['version']
    verified=read(case,'refunds')[0]['verified_at']
    expire_operation_naturally(case);fresh_certificate(case)
    response=reconcile(case);assert response.status_code==202,response.json().get('code')
    assert response.json()['state']=='UNKNOWN' and response.json()['version']==version+1
    assert read(case,'refunds')[0]['verified_at']==verified
    worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='UNKNOWN' and stable_identity(read(case,'refunds')[0])==identity
    assert len(read(case,'refund_attempts'))==1 and not read(case,'refund_retry_permissions')
    with closing(payer_connection(case)) as conn:
        assert conn.execute("SELECT count(*) FROM refund_journal WHERE kind='PREPARED'").fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM refund_permits').fetchone()[0]==0
    assert financial_effects(case)==0;assert_history(case,old)
    record(case,'UNKNOWN_CONTINUATION_QUERY_ONLY',attempts=1,permissions=0,financial_effects=0)


def payer_connection(case):
    from simulators.payment.refunds import RefundLedger
    from simulators.payment.main import Ledger
    return RefundLedger(Ledger(case.ledger)).connect()


def test_native_failed_fresh_retry_keeps_canonical_permit_protocol(case):
    start(case);worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='FAILED'
    assert reconcile(case).status_code==202
    old_permission=next(row for row in read(case,'outbox_messages') if row['kind']=='REFUND_PERMISSION')
    def response_lost(operation,payload):
        worker.provider_request(operation,payload)
        raise httpx.ReadTimeout('owned grant response loss')
    worker.process_one(case.db,old_permission['id'],response_lost)
    assert not read(case,'refund_retry_permissions')
    old=original_facts(case);identity=stable_identity(read(case,'refunds')[0]);version=read(case,'refunds')[0]['version']
    verified=read(case,'refunds')[0]['verified_at']
    expire_operation_naturally(case);restart_mock(case,'success');fresh_certificate(case)
    before=financial_counts(case)
    response=reconcile(case)
    assert (response.status_code,response.json()['code'])==(409,'REFUND_RETRY_NOT_AUTHORIZED')
    assert financial_counts(case)==before
    worker.process_one(case.db,old_permission['id'])  # Exact lost-grant replay, not financial retry.
    permissions=read(case,'refund_retry_permissions');assert len(permissions)==1 and permissions[0]['expires_at']<=utcnow()
    assert not read(case,'refund_permit_redemptions')
    response=reconcile(case);assert response.status_code==202,response.json().get('code')
    assert response.json()['state']=='FAILED' and response.json()['version']==version+1
    assert read(case,'refunds')[0]['verified_at']==verified
    worker.tick(case.db,development=True,settings=case.settings)  # Seal RESERVED generation1; no permission/effect.
    assert len(read(case,'refund_retry_permissions'))==1 and financial_effects(case)==0
    assert reconcile(case).status_code==202  # New explicit FAILED decision after authoritative seal.
    worker.tick(case.db,development=True,settings=case.settings)  # Canonical generation2 grant.
    assert len(read(case,'refund_retry_permissions'))==2 and not read(case,'refund_permit_redemptions')
    worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='SUCCEEDED' and stable_identity(read(case,'refunds')[0])==identity
    assert len(read(case,'refund_attempts'))==3 and len(read(case,'refund_permit_redemptions'))==1 and financial_effects(case)==1
    assert_history(case,old)
    record(case,'FAILED_CONTINUATION_VERIFIED',generations=[0,1,2],financial_effects=1)
