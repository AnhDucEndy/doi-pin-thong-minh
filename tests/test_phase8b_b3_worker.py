"""B3 focused development tests; NOT PostgreSQL/physical eligibility acceptance.

Real SQLAlchemy SQLite transactions + actual B2 HTTP/storage. Source authority
is synthetic in worker tests; separate controls exercise the actual guard code.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import secrets
import sys
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'services/backend')]

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import (Column as C, Table, MetaData, String, Integer, JSON, Uuid, DateTime,
                        create_engine, event, select, update, insert)
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import TypeDecorator

from app.api import payments as payment_api
from app.api.refunds import ReasonAction
from app.application import refund_processing as p, no_delivery as nd, payments
from app.application.identity import DomainError, utcnow
from app.config import Settings, ConfigNotReady
from app.domain.refund_protocol import PROTOCOL, fingerprint, require_isolated_database
from app.workers import refund as worker, payment as charge_worker
from simulators.payment.main import Ledger, create_app
from simulators.payment.refunds import RefundLedger
from simulators.payment.refund_callbacks import deliver

REAL_ELIGIBILITY = p.eligibility
REAL_AUTHORITY = nd.authority


class UTC(TypeDecorator):
    impl = DateTime; cache_ok = True
    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value else value


def table(metadata, name, specs):
    primary = 'id' if any(k == 'id' for k, _ in specs) else specs[0][0]
    return Table(name, metadata, *(C(k, t, primary_key=k == primary) for k, t in specs))


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')
    monkeypatch.setenv('PAYMENT_SERVICE_KEY', secrets.token_urlsafe(36))
    monkeypatch.setenv('PAYMENT_CALLBACK_KEY', secrets.token_urlsafe(36))
    m = MetaData();u = Uuid;d = UTC;s = String
    table(m, 'refunds', [('id',u),('payment_id',u),('requested_by',u),('provider_key',u),('provider_reference',s),
        ('state',s),('amount_minor',Integer),('reason',s),('verified_at',d),('version',Integer),('created_at',d)])
    table(m, 'payments', [('id',u),('swap_id',u),('provider_key',u),('provider_reference',s),('amount_minor',Integer),
        ('currency',s),('state',s),('verified_at',d)])
    table(m, 'refund_attempts', [('id',u),('refund_id',u),('generation',Integer),('permit_id',u),('created_at',d)])
    table(m, 'outbox_messages', [('id',u),('aggregate_type',s),('aggregate_id',u),('kind',s),('dedup_key',s),
        ('payload',JSON),('attempts',Integer),('next_attempt_at',d),('delivered_at',d),('created_at',d)])
    for col, default in [('attempts',0),('next_attempt_at',utcnow),('created_at',utcnow)]:
        from sqlalchemy import ColumnDefault
        m.tables['outbox_messages'].c[col].default = ColumnDefault(default)
    table(m, 'payment_events', [('id',u),('provider_event_id',s),('payment_id',u),('refund_id',u),
        ('payload_hash',s),('payload',JSON),('processed_at',d),('created_at',d)])
    table(m, 'audit_events', [('id',u),('actor_type',s),('actor_id',s),('aggregate_type',s),('aggregate_id',u),
        ('action',s),('before_data',JSON),('after_data',JSON),('correlation_id',u)])
    table(m, 'refund_retry_permissions', [('id',u),('refund_id',u),('prior_attempt_id',u),('prior_generation',Integer),
        ('attempt_id',u),('generation',Integer),('issued_at',d),('expires_at',d),('payload',JSON),('payload_hash',s)])
    table(m, 'refund_permit_redemptions', [('permit_id',u),('attempt_id',u),('redeemed_at',d)])
    table(m, 'refund_certificate_redemptions', [('certificate_id',u),('refund_id',u),('payment_id',u),('redeemed_at',d)])
    table(m, 'refund_certificate_revocations', [('id',u),('certificate_id',u)])
    table(m, 'refund_eligibility_certificates', [('id',u),('operation_id',u),('payment_id',u),('receipt_id',u),
        ('technician_attestation_id',u),('customer_attestation_id',u),('issued_by',u),('issuer_session_id',u),
        ('validated_at',d),('valid_until',d),('payload',JSON),('payload_hash',s)])
    table(m, 'users', [('id',u),('role',s),('state',s)])
    table(m, 'batteries', [('id',u),('location_kind',s),('holder_user_id',u),('compartment_id',u)])
    table(m, 'resource_reservations', [('id',u),('swap_id',u),('released_at',d)])
    from sqlalchemy import UniqueConstraint
    for name, columns in [('refunds',('payment_id',)),('refunds',('provider_key',)),('refunds',('provider_reference',)),
        ('refund_attempts',('refund_id','generation')),('payment_events',('provider_event_id',)),
        ('outbox_messages',('dedup_key',)),('refund_retry_permissions',('refund_id','generation')),
        ('refund_permit_redemptions',('attempt_id',))]:
        m.tables[name].append_constraint(UniqueConstraint(*columns))
    engine = create_engine('sqlite:///' + str(tmp_path/'backend.sqlite3'), connect_args={'check_same_thread':False,'timeout':10})
    @event.listens_for(engine, 'connect')
    def configure(conn, record):
        conn.isolation_level = None
    @event.listens_for(engine, 'begin')
    def begin(conn):
        conn.exec_driver_sql('BEGIN IMMEDIATE')  # Test-only serialization, not PG lock evidence.
    m.create_all(engine)
    db = SimpleNamespace(engine=engine, sessions=sessionmaker(engine,expire_on_commit=False), table=lambda n:m.tables[n])
    charge = payment_api.ProviderChargeRequest(payment_id=uuid4(),swap_id=uuid4(),provider_key=uuid4(),amount_minor=9000,currency='VND')
    provider = Ledger(tmp_path/'provider.sqlite3');paid = provider.charge(charge)
    rid,key,aid,oid,admin,sid,cert,op = [uuid4() for _ in range(8)]
    swap = {'id':charge.swap_id,'station_id':uuid4(),'version':2,'state':'COMPENSATING','customer_id':uuid4()}
    case = {'id':uuid4(),'state':'EVIDENCE_RECORDED','version':3,'new_pin_delivered':'NO','operation_id':op}
    with db.sessions.begin() as session:
        session.execute(insert(db.table('payments')).values(id=charge.payment_id,swap_id=charge.swap_id,provider_key=charge.provider_key,
            provider_reference=paid['provider_reference'],amount_minor=9000,currency='VND',state='SUCCEEDED',verified_at=utcnow()))
        session.execute(insert(db.table('refunds')).values(id=rid,payment_id=charge.payment_id,requested_by=admin,provider_key=key,
            state='REQUESTED',amount_minor=9000,reason='test',version=1,created_at=utcnow()))
        session.execute(insert(db.table('refund_attempts')).values(id=aid,refund_id=rid,generation=0,created_at=utcnow()))
        session.execute(insert(db.table('batteries')).values(id=uuid4(),location_kind='COMPARTMENT',compartment_id=uuid4()))
        for _ in range(3):session.execute(insert(db.table('resource_reservations')).values(id=uuid4(),swap_id=charge.swap_id))
    original_lock = p.lock_context
    def synthetic_context(session, db, identity, **kwargs):
        refund = p.assets.get_row(session,db,'refunds',identity)
        return dict(refund=dict(refund),charge=dict(p.assets.get_row(session,db,'payments',charge.payment_id)),
            swap=deepcopy(swap),case=deepcopy(case),attempt=p.latest(session,db,identity),tokens={},
            message=dict(p.assets.get_row(session,db,'outbox_messages',kwargs['outbox_id'])) if kwargs.get('outbox_id') else None)
    monkeypatch.setattr(p,'lock_context',synthetic_context)
    monkeypatch.setattr(p,'advisory_lock',lambda *a:None)
    monkeypatch.setattr(p,'eligibility',lambda *a:None)
    monkeypatch.setattr(nd,'authority',lambda *a:None)
    with db.sessions.begin() as session:
        ctx=synthetic_context(session,db,rid)
        session.execute(insert(db.table('outbox_messages')).values(id=oid,aggregate_type='refund',aggregate_id=rid,kind='REFUND',
            dedup_key='refund:'+str(rid)+':attempt:'+str(aid),payload={'command':p.command(ctx),'eligibility':{'certificate_id':str(cert),'operation_id':str(op)}}))
    provider_app=create_app(provider.path,enable_refunds=True)
    http=TestClient(provider_app);http.__enter__()
    class Client:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def post(self,url,**kwargs):return http.post(url,**kwargs)
        def get(self,url,**kwargs):return http.get(url,**kwargs)
    def client_factory(**kwargs):
        assert kwargs=={'timeout':5,'trust_env':False,'follow_redirects':False}
        return Client()
    monkeypatch.setattr(worker.httpx,'Client',client_factory)
    monkeypatch.setenv('PAYMENT_MOCK_URL','http://127.0.0.1:8001')
    value=SimpleNamespace(db=db,rid=rid,oid=oid,aid=aid,admin=admin,sid=sid,cert=cert,op=op,swap=swap,case=case,
        provider=provider,refunds=provider_app.state.refunds,original_lock=original_lock)
    yield value
    http.__exit__(None,None,None);engine.dispose()


def rows(lab, name):
    with lab.db.sessions() as session:return [dict(r) for r in session.execute(select(lab.db.table(name))).mappings()]


def context(lab, session):return p.lock_context(session,lab.db,lab.rid)


def due(lab, identity):
    # Synthetic backend scheduling clock only; no provider timestamps edited.
    with lab.db.sessions.begin() as session:
        session.execute(update(lab.db.table('outbox_messages')).where(lab.db.table('outbox_messages').c.id==identity)
            .values(next_attempt_at=utcnow()-timedelta(seconds=1)))


def effects(lab):
    with closing(lab.refunds.connect()) as c:return c.execute('SELECT coalesce(sum(effect_count),0) FROM refund_masters').fetchone()[0]


def callback_app(lab):
    app=FastAPI();app.state.db=lab.db;app.state.refund_development=True
    @app.exception_handler(DomainError)
    async def error(request,exc):return JSONResponse(status_code=exc.status,content={'code':exc.code})
    def session():
        with lab.db.sessions.begin() as s:yield s
    app.include_router(payment_api.build_router(session,lambda:None,lambda:None,lambda *a:None))
    return app


def test_default_off_and_target_refusals():
    from app.main import create_app as backend_app
    original=Settings('postgresql+psycopg://u:p@127.0.0.1:5433/doi_pin','pc_dev_b1b')
    assert backend_app(original).state.refund_development is False
    with pytest.raises(ConfigNotReady):backend_app(original,enable_refund_development=True)
    with pytest.raises(ConfigNotReady):worker.tick(None)
    for port,db,schema in [(5432,'doi_pin','doi_pin'),(5448,'doi_pin_g6_df268aa6e107','phase5_test_any'),(5455,'doi_pin','b3_test_x')]:
        with pytest.raises(ConfigNotReady):require_isolated_database(Settings(f'postgresql+psycopg://u:p@127.0.0.1:{port}/{db}',schema))
    require_isolated_database(Settings('postgresql+psycopg://u:p@127.0.0.1:5455/b3_test_x','b3_test_x'))


def test_0011_grant_inventory_identical_to_0010():
    from tools.provision_database import columns_for,grant_plan,ProvisioningError
    assert columns_for('0011_refund_retry_claim')==columns_for('0010_no_delivery_eligibility')
    assert grant_plan('0011_refund_retry_claim')==grant_plan('0010_no_delivery_eligibility')
    with pytest.raises(ProvisioningError):grant_plan('0011_refund_retry_claim','reference-readonly')


def test_real_b2_concurrent_claims_and_no_asset_payment_writes(lab):
    before={name:rows(lab,name) for name in ('payments','batteries','resource_reservations')};swap=deepcopy(lab.swap);case=deepcopy(lab.case);calls=[]
    def transport(op,payload):calls.append(op);return worker.provider_request(op,payload)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _:worker.process_one(lab.db,lab.oid,transport),range(3)))
    assert calls==['ATTEMPT_REFUND'] and effects(lab)==1
    assert rows(lab,'refunds')[0]['state']=='SUCCEEDED'
    assert {name:rows(lab,name) for name in before}==before and lab.swap==swap and lab.case==case
    assert rows(lab,'outbox_messages')[0]['attempts']==1


@pytest.mark.parametrize('stage',['before_http','after_acceptance','lost_response'])
def test_real_b2_crash_and_restart_query_only(lab,stage):
    def transport(op,payload):
        if stage=='before_http':raise SystemExit('owned crash simulation')
        if stage=='lost_response':lab.refunds.scenario='lost-response'
        result=worker.provider_request(op,payload)
        raise SystemExit('owned crash simulation')
    if stage=='lost_response':
        worker.process_one(lab.db,lab.oid,transport)
    else:
        with pytest.raises(SystemExit):worker.process_one(lab.db,lab.oid,transport)
    due(lab,lab.oid);calls=[]
    def query(op,payload):calls.append(op);return worker.provider_request(op,payload)
    worker.process_one(lab.db,lab.oid,query)
    assert calls==['STATUS']
    assert rows(lab,'refunds')[0]['state']==('UNKNOWN' if stage=='before_http' else 'SUCCEEDED')
    assert effects(lab)==(0 if stage=='before_http' else 1)


@pytest.mark.parametrize('change',[{'amount_minor':1},{'provider_key':str(uuid4())},{'attempt_id':str(uuid4())},
    {'generation':1},{'provider_reference':'wrong'},{'payment_id':str(uuid4())}])
def test_bad_callback_never_poison_inbox(lab,change):
    worker.process_one(lab.db,lab.oid)
    with closing(lab.refunds.connect()) as c:value=json.loads(c.execute('SELECT payload FROM refund_callback_events').fetchone()[0])
    if 'provider_reference' in change:
        # Bind an existing success reference to detect a mismatched receipt.
        assert rows(lab,'refunds')[0]['provider_reference']!=change['provider_reference']
    with pytest.raises(DomainError):
        with lab.db.sessions.begin() as session:p.receive(session,lab.db,{**value,**change})
    assert not [r for r in rows(lab,'payment_events') if r['provider_event_id']==value['provider_event_id']]
    with lab.db.sessions.begin() as session:assert p.receive(session,lab.db,value)['duplicate'] is False
    with lab.db.sessions.begin() as session:assert p.receive(session,lab.db,value)['duplicate'] is True
    assert rows(lab,'refunds')[0]['state']=='SUCCEEDED' and effects(lab)==1


def test_actual_callback_route_auth_delivery_loss_and_durable_dedup(lab):
    worker.process_one(lab.db,lab.oid)
    app=callback_app(lab)
    with TestClient(app) as http:
        with closing(lab.refunds.connect()) as c:body=json.loads(c.execute('SELECT payload FROM refund_callback_events').fetchone()[0])
        assert http.post('/v1/payment-events',json=body).status_code==401
        assert http.post('/v1/payment-events',json=body,headers={'X-Payment-Key':'wrong'}).status_code==401
        class Lost:
            def post(self,url,**kw):
                result=http.post(url,**kw);assert result.status_code==202
                raise httpx.ReadTimeout('response lost')
        assert deliver(lab.refunds,'http://127.0.0.1/v1/payment-events',client=Lost())==0
        assert deliver(lab.refunds,'http://127.0.0.1/v1/payment-events',client=http)==1
        assert deliver(RefundLedger(Ledger(lab.provider.path)),'http://127.0.0.1/v1/payment-events',client=http)==0
        assert len([e for e in rows(lab,'payment_events') if e['provider_event_id']==body['provider_event_id']])==1
        changed={**body,'result':'FAILED'}
        assert http.post('/v1/payment-events',json=changed,headers={'X-Payment-Key':os.environ['PAYMENT_CALLBACK_KEY']}).status_code==409


def test_real_b2_failed_permission_register_consume_success(lab):
    lab.refunds.scenario='failure';worker.process_one(lab.db,lab.oid)
    assert rows(lab,'refunds')[0]['state']=='FAILED'
    actor={'user':{'id':lab.admin},'session':{'id':lab.sid}}
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session)
        p.reconcile(session,lab.db,ctx,actor,ReasonAction(expected_version=ctx['refund']['version'],reason='retry'))
    job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_PERMISSION')
    worker.process_one(lab.db,job['id'])
    permissions=rows(lab,'refund_retry_permissions');assert len(permissions)==1
    assert not rows(lab,'refund_permit_redemptions') and len(rows(lab,'refund_attempts'))==2
    lab.refunds.scenario='success'
    next_job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND' and r['id']!=lab.oid)
    worker.process_one(lab.db,next_job['id'])
    assert rows(lab,'refunds')[0]['state']=='SUCCEEDED' and effects(lab)==1
    assert len(rows(lab,'refund_permit_redemptions'))==1
    assert rows(lab,'refunds')[0]['provider_key']==UUID(job['payload']['command']['provider_key'])


def test_unknown_seal_authority_never_becomes_retry(lab):
    with pytest.raises(SystemExit):worker.process_one(lab.db,lab.oid,lambda *a:(_ for _ in ()).throw(SystemExit()))
    due(lab,lab.oid);worker.process_one(lab.db,lab.oid)
    actor={'user':{'id':lab.admin},'session':{'id':lab.sid}}
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,actor,ReasonAction(expected_version=ctx['refund']['version'],reason='query'))
    seal=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_SEAL')
    worker.process_one(lab.db,seal['id'])
    assert rows(lab,'refunds')[0]['state']=='FAILED' and effects(lab)==0
    assert not rows(lab,'refund_retry_permissions') and len(rows(lab,'refund_attempts'))==1


def test_refusal_before_claim_has_no_marker_or_effect(lab,monkeypatch):
    def invalid(*a):raise DomainError(422,'REFUND_EVIDENCE_REQUIRED')
    monkeypatch.setattr(p,'eligibility',invalid)
    with pytest.raises(DomainError):worker.process_one(lab.db,lab.oid)
    assert rows(lab,'outbox_messages')[0]['attempts']==0
    assert rows(lab,'refunds')[0]['state']=='REQUESTED' and effects(lab)==0


def test_audit_failure_rolls_back_claim(lab,monkeypatch):
    def invalid(*a,**k):raise RuntimeError('synthetic storage failure')
    monkeypatch.setattr(p,'audit',invalid)
    with pytest.raises(RuntimeError):worker.process_one(lab.db,lab.oid)
    assert rows(lab,'outbox_messages')[0]['attempts']==0 and rows(lab,'refunds')[0]['state']=='REQUESTED'
    assert effects(lab)==0


def test_charge_worker_excludes_refund_inbox(lab,monkeypatch):
    payment_id=rows(lab,'payments')[0]['id']
    with lab.db.sessions.begin() as session:
        session.execute(insert(lab.db.table('payment_events')).values(id=uuid4(),provider_event_id=str(uuid4()),
            payment_id=payment_id,refund_id=lab.rid,payload_hash='x',payload={}))
    monkeypatch.setattr(charge_worker.payments,'apply_result',lambda *a:pytest.fail('Refund reached Charge'))
    charge_worker.process_events(lab.db)
    assert rows(lab,'payment_events')[0]['processed_at'] is None


def test_charge_callback_original_branch_preserved(lab,monkeypatch):
    charge=rows(lab,'payments')[0]
    monkeypatch.setattr(payments,'advisory_lock',lambda *a:None)
    monkeypatch.setattr(payments,'lock',lambda *a:(lab.swap,charge))
    app=callback_app(lab)
    body={k:str(charge[k]) if isinstance(charge[k],UUID) else charge[k] for k in
        ('provider_key','provider_reference','amount_minor','currency')}
    body.update(provider_event_id=str(uuid4()),payment_id=str(charge['id']),result='SUCCEEDED')
    with TestClient(app) as client:
        headers={'X-Payment-Key':os.environ['PAYMENT_CALLBACK_KEY']}
        assert client.post('/v1/payment-events',json=body,headers=headers).status_code==202
        assert client.post('/v1/payment-events',json={**body,'refund_id':None},headers=headers).status_code==422
        assert client.post('/v1/payment-events',json={**body,'attempt_id':str(uuid4())},headers=headers).status_code==422
    assert rows(lab,'payment_events')[0]['refund_id'] is None and not effects(lab)


@pytest.mark.parametrize('fault',['none','expired','revoked','redemption','case','charge','session','quiescence'])
def test_actual_dispatch_guard_synthetic_source_facts(lab,monkeypatch,fault):
    issuer,token,receipt,tech,customer,boot,ledger=[uuid4() for _ in range(7)]
    now=utcnow();payload={'case_version':3,'swap_version':1,'boot_id':str(boot),'ledger_id':str(ledger),'fence_generation':1}
    with lab.db.sessions.begin() as session:
        session.execute(insert(lab.db.table('users')).values(id=issuer,role='TECHNICIAN',state='ACTIVE'))
        session.execute(insert(lab.db.table('refund_eligibility_certificates')).values(id=lab.cert,operation_id=lab.op,
            payment_id=p.assets.get_row(session,lab.db,'refunds',lab.rid)['payment_id'],
            receipt_id=receipt,technician_attestation_id=tech,customer_attestation_id=customer,issued_by=issuer,
            issuer_session_id=token,validated_at=now-timedelta(seconds=1),valid_until=now+timedelta(seconds=10),
            payload=payload,payload_hash=fingerprint(payload)))
        session.execute(insert(lab.db.table('refund_certificate_redemptions')).values(certificate_id=lab.cert,
            refund_id=lab.rid,payment_id=p.assets.get_row(session,lab.db,'refunds',lab.rid)['payment_id'],redeemed_at=now))
        if fault=='expired':session.execute(update(lab.db.table('refund_eligibility_certificates')).values(valid_until=now-timedelta(seconds=1)))
        if fault=='revoked':session.execute(insert(lab.db.table('refund_certificate_revocations')).values(id=uuid4(),certificate_id=lab.cert))
        if fault=='redemption':session.execute(update(lab.db.table('refund_certificate_redemptions')).values(refund_id=uuid4()))
    operation={'id':lab.op,'created_by':issuer}
    monkeypatch.setattr(nd,'operation',lambda *a:operation)
    monkeypatch.setattr(nd,'authority',REAL_AUTHORITY)
    monkeypatch.setattr(p.assets,'scope',lambda *a:None)  # Synthetic station assignment only.
    def source(*args,**kwargs):
        assert kwargs=={'refund_id':lab.rid}
        if fault=='quiescence':raise DomainError(409,'QUIESCENCE_REQUIRED')
        return ({'SIMULATOR':{'id':receipt},'TECHNICIAN':{'id':tech},'CUSTOMER':{'id':customer}},
            SimpleNamespace(quiescence=SimpleNamespace(ledger_id=ledger,fence_generation=1)),{'boot_id':boot},now+timedelta(seconds=10))
    monkeypatch.setattr(nd,'certificate_proof',source)
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);ctx['tokens']={token:{'user_id':issuer,'revoked_at':now if fault=='session' else None,'expires_at':now+timedelta(seconds=60)}}
        if fault=='case':ctx['case']['new_pin_delivered']='UNKNOWN'
        if fault=='charge':ctx['charge']['state']='FAILED'
        args=(session,lab.db,ctx,p.assets.get_row(session,lab.db,'outbox_messages',lab.oid)['payload'])
        if fault=='none':REAL_ELIGIBILITY(*args)
        else:
            with pytest.raises(DomainError):REAL_ELIGIBILITY(*args)
    assert effects(lab)==0 and rows(lab,'outbox_messages')[0]['attempts']==0


@pytest.mark.parametrize('fault',['none','extra_version','wrong_certificate','missing_audit','wrong_actor','wrong_post_state'])
def test_exact_own_intent_version_mapping_only(lab,fault):
    payload={'case_version':3,'swap_version':1};payment=rows(lab,'payments')[0]
    with lab.db.sessions.begin() as session:
        session.execute(insert(lab.db.table('refund_eligibility_certificates')).values(id=lab.cert,operation_id=lab.op,
            payment_id=payment['id'],payload=payload,payload_hash=fingerprint(payload)))
        session.execute(insert(lab.db.table('refund_certificate_redemptions')).values(certificate_id=lab.cert,refund_id=lab.rid,payment_id=payment['id']))
        if fault!='missing_audit':session.execute(insert(lab.db.table('audit_events')).values(id=uuid4(),actor_type='USER',
            actor_id=str(uuid4() if fault=='wrong_actor' else lab.admin),aggregate_type='refund',aggregate_id=lab.rid,action='REFUND_REQUEST_CREATED',
            before_data={'refund':None,'recovery_snapshot':{'swap':{'id':str(lab.swap['id']),'version':1}}},
            after_data={'refund':{'id':str(lab.rid)},'references':{'certificate_id':str(uuid4() if fault=='wrong_certificate' else lab.cert)},
                'recovery_snapshot':{'swap':{'id':str(lab.swap['id']),'version':2,'state':'COMPLETED' if fault=='wrong_post_state' else 'COMPENSATING'}}}))
        swap={**lab.swap,'version':3 if fault=='extra_version' else 2}
        assert nd.refund_intent_version(session,lab.db,swap,lab.case,{'id':lab.op,'base_swap_version':1},lab.rid)==(fault=='none')


def registered_retry(lab):
    lab.refunds.scenario='failure';worker.process_one(lab.db,lab.oid)
    actor={'user':{'id':lab.admin},'session':{'id':lab.sid}}
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,actor,
            ReasonAction(expected_version=ctx['refund']['version'],reason='fresh decision'))
    job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_PERMISSION')
    worker.process_one(lab.db,job['id'])
    return next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND' and r['id']!=lab.oid)


@pytest.mark.parametrize('fault',['expiry','hash','binding','authority'])
def test_retry_refusal_never_consumes_or_dispatches(lab,monkeypatch,fault):
    job=registered_retry(lab)
    with lab.db.sessions.begin() as session:
        table=lab.db.table('refund_retry_permissions');permission=dict(session.execute(select(table)).mappings().one())
        if fault=='expiry':session.execute(update(table).values(expires_at=utcnow()-timedelta(seconds=1)))
        if fault=='hash':session.execute(update(table).values(payload_hash='0'*64))
        if fault=='binding':
            value=deepcopy(permission['payload']);value['payment_id']=str(uuid4())
            session.execute(update(table).values(payload=value,payload_hash=fingerprint(value)))
    if fault=='authority':
        def denied(*a):raise DomainError(401,'SESSION_REVOKED')
        monkeypatch.setattr(nd,'authority',denied)
    with pytest.raises(DomainError):worker.process_one(lab.db,job['id'])
    assert not rows(lab,'refund_permit_redemptions') and effects(lab)==0
    assert next(r for r in rows(lab,'outbox_messages') if r['id']==job['id'])['attempts']==0


def test_final_source_revalidation_rolls_back_claim(lab,monkeypatch):
    calls=[]
    def expires(*a):
        calls.append(1)
        if len(calls)==2:raise DomainError(422,'EVENT_STALE')
    monkeypatch.setattr(p,'eligibility',expires)
    with pytest.raises(DomainError):worker.process_one(lab.db,lab.oid)
    assert len(calls)==2 and rows(lab,'refunds')[0]['state']=='REQUESTED'
    assert not rows(lab,'audit_events') and rows(lab,'outbox_messages')[0]['attempts']==0 and effects(lab)==0


def test_b2_timeout_stays_unknown_without_new_financial_request(lab,monkeypatch):
    lab.refunds.scenario='timeout';worker.process_one(lab.db,lab.oid)
    assert rows(lab,'refunds')[0]['state']=='UNKNOWN'
    due(lab,lab.oid);operations=[]
    def request(op,payload):operations.append(op);return worker.provider_request(op,payload)
    worker.process_one(lab.db,lab.oid,request)
    assert operations==['STATUS'] and effects(lab)==0 and len(rows(lab,'refund_attempts'))==1


def test_late_failure_no_downgrade_and_query_not_dispatch(lab):
    worker.process_one(lab.db,lab.oid)
    with closing(lab.refunds.connect()) as c:success=json.loads(c.execute('SELECT payload FROM refund_callback_events').fetchone()[0])
    failure={**success,'provider_event_id':str(uuid4()),'result':'FAILED'}
    before=rows(lab,'refunds')[0]
    with lab.db.sessions.begin() as session:p.receive(session,lab.db,failure)
    with lab.db.sessions.begin() as session:assert p.receive(session,lab.db,failure)['duplicate'] is True
    assert rows(lab,'refunds')[0]==before
    conflicts=[r for r in rows(lab,'audit_events') if r['action']=='REFUND_RESULT_CONFLICT'];assert len(conflicts)==1
    query=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_STATUS');calls=[]
    def request(op,payload):calls.append(op);return worker.provider_request(op,payload)
    worker.process_one(lab.db,query['id'],request)
    assert calls==['STATUS'] and effects(lab)==1


def test_legacy_callback_cannot_map_after_successor_registration(lab):
    registered_retry(lab)
    with closing(lab.refunds.connect()) as c:value=json.loads(c.execute('SELECT payload FROM refund_callback_events').fetchone()[0])
    legacy={k:v for k,v in value.items() if k not in ('protocol_version','attempt_id','generation')}
    with pytest.raises(DomainError):
        with lab.db.sessions.begin() as session:p.receive(session,lab.db,legacy,legacy=True)
    assert not [e for e in rows(lab,'payment_events') if e['provider_event_id']==legacy['provider_event_id']]


def test_claim_recovery_does_not_require_revoked_interactive_session(lab,monkeypatch):
    job=registered_retry(lab)
    lab.refunds.scenario='timeout';worker.process_one(lab.db,job['id'])
    due(lab,job['id'])
    def denied(*a):raise DomainError(401,'SESSION_REVOKED')
    monkeypatch.setattr(nd,'authority',denied)
    worker.process_one(lab.db,job['id'])
    assert rows(lab,'refunds')[0]['state']=='UNKNOWN' and effects(lab)==0


def test_legacy_result_cannot_satisfy_versioned_worker(lab):
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session)
        with pytest.raises(DomainError):p.bind_result(session,lab.db,ctx,
            {'provider_key':str(ctx['refund']['provider_key']),'provider_reference':'legacy','amount_minor':9000,'currency':'VND','result':'SUCCEEDED'})
    assert rows(lab,'refunds')[0]['state']=='REQUESTED' and effects(lab)==0


def test_grant_must_carry_exact_stored_authoritative_denial(lab):
    lab.refunds.scenario='failure';worker.process_one(lab.db,lab.oid)
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,
            {'user':{'id':lab.admin},'session':{'id':lab.sid}},ReasonAction(expected_version=ctx['refund']['version'],reason='retry'))
    job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_PERMISSION')
    def invalid(operation,payload):
        value=worker.provider_request(operation,payload)
        value['permit']['no_effect_receipt']['journal_hash']='0'*64
        return value
    with pytest.raises(DomainError):worker.process_one(lab.db,job['id'],invalid)
    assert not rows(lab,'refund_retry_permissions') and len(rows(lab,'refund_attempts'))==1
    assert effects(lab)==0


@pytest.mark.parametrize('fault',['none','database','schema','revision','engine'])
def test_connected_admission_and_api_startup_fail_closed(monkeypatch,fault):
    # Synthetic catalog receipts: validates the startup gate, NOT actual PG.
    from sqlalchemy.engine import make_url
    from app.main import create_app as backend_app
    import app.main as main
    settings=Settings('postgresql+psycopg://u:p@127.0.0.1:5455/b3_test_x','b3_test_x')
    disposed=[];calls=[]
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,sql):
            assert str(sql)=='SELECT current_database(), current_schema()'
            calls.append('catalog')
            return self
        def one(self):return ('wrong' if fault=='database' else 'b3_test_x','wrong' if fault=='schema' else 'b3_test_x')
        def scalar(self,sql):
            calls.append('revision');return '0010_no_delivery_eligibility' if fault=='revision' else '0011_refund_retry_claim'
    metadata=MetaData();revision=Table('alembic_version',metadata,C('version_num',String))
    db=SimpleNamespace(engine=SimpleNamespace(url=make_url(settings.database_url if fault!='engine' else
        'postgresql+psycopg://u:p@127.0.0.1:5448/doi_pin_g6_df268aa6e107'),dispose=lambda:disposed.append(True)),
        sessions=Session,table=lambda name:revision)
    monkeypatch.setattr(main,'Database',lambda config:db)
    app=backend_app(settings,enable_refund_development=True)
    if fault=='none':
        with TestClient(app) as client:assert client.get('/nonexistent').status_code==404
        assert calls==['catalog','revision']
    else:
        with pytest.raises(ConfigNotReady):
            with TestClient(app):pass
        if fault=='engine':assert calls==[]
    assert disposed==[True]


def test_lost_grant_response_expiry_is_recorded_and_explicitly_sealable(lab):
    lab.refunds.scenario='failure';worker.process_one(lab.db,lab.oid)
    actor={'user':{'id':lab.admin},'session':{'id':lab.sid}}
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,actor,
            ReasonAction(expected_version=ctx['refund']['version'],reason='retry'))
    job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_PERMISSION')
    def lost(operation,payload):
        worker.provider_request(operation,payload)
        raise httpx.ReadTimeout('grant response lost')
    worker.process_one(lab.db,job['id'],lost)
    assert not rows(lab,'refund_retry_permissions') and len(rows(lab,'refund_attempts'))==1
    with closing(lab.refunds.connect()) as c:expires=c.execute('SELECT expires_at FROM refund_permits').fetchone()[0]
    time.sleep(max(0,expires-time.time())+.03)  # Actual provider15s TTL, no timestamp rewrite.
    due(lab,job['id']);worker.process_one(lab.db,job['id'])
    assert len(rows(lab,'refund_retry_permissions'))==1 and len(rows(lab,'refund_attempts'))==2
    assert len([r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND'])==1
    assert not rows(lab,'refund_permit_redemptions') and effects(lab)==0
    assert next(r for r in rows(lab,'audit_events') if r['action']=='REFUND_DISPATCH_BLOCKED')['after_data']['references']['code']=='REFUND_PERMIT_EXPIRED'
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,actor,
            ReasonAction(expected_version=ctx['refund']['version'],reason='explicit seal'))
    seal=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_SEAL')
    worker.process_one(lab.db,seal['id'])
    assert any(r['payload'].get('generation')==1 and r['payload'].get('no_effect_receipt') for r in rows(lab,'payment_events'))
    assert effects(lab)==0 and len(rows(lab,'refund_attempts'))==2


def test_permission_receipt_survives_authority_loss_without_dispatch(lab,monkeypatch):
    lab.refunds.scenario='failure';worker.process_one(lab.db,lab.oid)
    with lab.db.sessions.begin() as session:
        ctx=context(lab,session);p.reconcile(session,lab.db,ctx,
            {'user':{'id':lab.admin},'session':{'id':lab.sid}},ReasonAction(expected_version=ctx['refund']['version'],reason='retry'))
    job=next(r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND_PERMISSION')
    def response(operation,payload):
        value=worker.provider_request(operation,payload)
        def denied(*a):raise DomainError(401,'SESSION_REVOKED')
        monkeypatch.setattr(nd,'authority',denied)
        return value
    worker.process_one(lab.db,job['id'],response)
    assert len(rows(lab,'refund_retry_permissions'))==1
    assert len([r for r in rows(lab,'outbox_messages') if r['kind']=='REFUND'])==1
    assert not rows(lab,'refund_permit_redemptions') and effects(lab)==0
    assert next(r for r in rows(lab,'audit_events') if r['action']=='REFUND_DISPATCH_BLOCKED')['after_data']['references']['code']=='SESSION_REVOKED'
