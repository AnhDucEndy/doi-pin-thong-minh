"""Explicit new B3 target only. Native PG/API/current Simulator, not B5 acceptance.

Run standalone with --noconftest. No historical schema, credential or cleanup.
Each case retains one new schema in the single approved new B3 database.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import json
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from uuid import UUID, uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend'),str(ROOT/'tests')]

from alembic import command as alembic_command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine,insert,select,text,update
from sqlalchemy.exc import DBAPIError

from app.config import Settings,approved_policy,ConfigNotReady
from app.infrastructure.db import Database
from app.main import create_app
from app.seed import seed,demo_id
from app.application import refund_processing as processing
from app.application.identity import DomainError,utcnow
from app.workers import refund as worker,payment as charge_worker
from simulators.payment.main import Ledger
from simulators.payment.refunds import RefundLedger
from simulators.payment.refund_callbacks import deliver
from tools.provision_database import provision_roles,apply_grants
from test_phase1 import headers,create_customer
from test_phase8b_b1b_certificate import three_sources,decide
from test_phase8b_b1b_no_delivery import facts
import test_phase8b_b1b_no_delivery as source_helpers


class PrivateEnvironment(dict):
    def __repr__(self):return '<B3 isolated environment; secrets redacted>'


class Case:
    def __repr__(self):return '<B3 PG case '+self.schema+'>'


def document(path,value):
    with path.open('x',encoding='utf-8') as f:json.dump(value,f,indent=2,default=str)


@pytest.fixture
def case(tmp_path,monkeypatch,request):
    assert os.environ.get('PYTHON_DOTENV_DISABLED')=='1'
    profile=Path(os.environ['B34_PROFILE']).resolve()
    assert profile.is_relative_to(ROOT/'.local/pc-b1b') and profile.name=='private.json'
    settings=Settings(os.environ['DATABASE_URL'],os.environ['DATABASE_SCHEMA'])
    from app.domain.refund_protocol import require_isolated_database
    require_isolated_database(settings)
    target=json.loads((profile.parent/'TARGET_IDENTITY.json').read_text())
    from sqlalchemy.engine import make_url
    url=make_url(settings.database_url)
    assert target['port']==url.port and target['database']==url.database
    value=Case();value.schema='b3_test_'+uuid4().hex[:16];value.path=tmp_path
    document(tmp_path/'schema_plan.json',{'schema':value.schema,'database':target['database'],
        'system_identifier':target['system_identifier'],'node_id':request.node.nodeid,'retained':True})
    monkeypatch.setenv('DATABASE_SCHEMA',value.schema)
    admin=create_engine(os.environ['DATABASE_ADMIN_URL'],hide_parameters=True)
    with admin.begin() as conn:
        assert conn.execute(text('SELECT current_database(),system_identifier::text FROM pg_control_system()')).one()==(
            target['database'],target['system_identifier'])
        cursor=conn.connection.driver_connection.cursor()
        cursor.execute('SELECT 1 FROM pg_namespace WHERE nspname=%s',(value.schema,));assert cursor.fetchone() is None
        provision_roles(cursor,value.schema);cursor.close()
    compensation=request.node.module.__name__.split('.')[-1]=='test_phase8c_postgres'
    revision='0012_compensation' if compensation else '0011_refund_retry_claim'
    alembic_command.upgrade(Config(str(ROOT/'services/backend/alembic.ini')),revision)
    with admin.begin() as conn:
        cursor=conn.connection.driver_connection.cursor();assert apply_grants(cursor,value.schema)==revision;cursor.close()
    owner=Database(Settings(os.environ['MIGRATION_DATABASE_URL'],value.schema))
    passwords={name:secrets.token_urlsafe(24) for name in ('admin','customer','technician')}
    keys={code:secrets.token_urlsafe(32) for code in ('S01','S02')}
    seed(owner,passwords,keys)
    settings=Settings(os.environ['DATABASE_URL'],value.schema)
    environment=PrivateEnvironment(settings=settings,owner=owner.engine,seed_db=owner,passwords=passwords,keys=keys)
    value.settings=settings;value.admin=admin;value.owner=owner;value.environment=environment
    value.client=TestClient(create_app(settings,enable_refund_development=True,enable_compensation_development=compensation));value.client.__enter__()
    value.db=value.client.app.state.db;value.auth_cache={};value.sim=None;value.notes={};value.processes=[]
    def auth(name='customer'):
        if name not in value.auth_cache:
            response=value.client.post('/v1/auth/login',json={'username':name,'password':passwords[name]})
            assert response.status_code==200,response.json().get('code')
            value.auth_cache[name]={'Authorization':'Bearer '+response.json()['access_token']}
        return dict(value.auth_cache[name])
    value.auth=auth
    for name in ('admin','customer','technician'):auth(name)
    with socket.socket() as s:s.bind(('127.0.0.1',0));provider_port=s.getsockname()[1]
    value.provider_url='http://127.0.0.1:'+str(provider_port);value.ledger=tmp_path/'provider.sqlite3'
    child_env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP') or k in
        ('PAYMENT_SERVICE_KEY','PAYMENT_CALLBACK_KEY','PYTHON_DOTENV_DISABLED','PYTHONDONTWRITEBYTECODE','PYTHONIOENCODING')}
    child_env['PYTHON_DOTENV_DISABLED']='1';child_env['PYTHONDONTWRITEBYTECODE']='1'
    # Scenarios are selected per case before any Refund request; never rewrite
    # a historical ledger/result or original charge.
    scenario='failure' if 'retry' in request.node.name else 'lost-response' if 'lost_response' in request.node.name else 'success'
    code="""import sys
sys.path[:0]=[sys.argv[1],sys.argv[1]+'/services/backend',sys.argv[1]+'/.venv/Lib/site-packages']
import uvicorn
from simulators.payment.main import create_app
uvicorn.run(create_app(sys.argv[2],enable_refunds=True,refund_scenario=sys.argv[4]),host='127.0.0.1',port=int(sys.argv[3]),access_log=False)
"""
    stdout=(tmp_path/'provider.stdout').open('xb');stderr=(tmp_path/'provider.stderr').open('xb')
    value.python=str(Path(sys._base_executable).resolve())
    provider_argv=[value.python,'-I','-B','-c',code,str(ROOT),str(value.ledger),str(provider_port),scenario]
    provider=subprocess.Popen(provider_argv,
        env=child_env,stdout=stdout,stderr=stderr,creationflags=subprocess.CREATE_NO_WINDOW)
    value.provider_command=provider_argv;value.provider_environment=child_env
    value.processes.append(provider)
    try:
        deadline=time.monotonic()+15
        while True:
            assert provider.poll() is None,'Owned B2 provider exited during startup'
            try:
                with httpx.Client(timeout=.5,trust_env=False) as http:
                    response=http.get(value.provider_url+'/mock/v1/charges/'+str(uuid4()))
                if response.status_code==401:break
            except httpx.HTTPError:pass
            assert time.monotonic()<deadline,'Owned B2 startup timeout';threading.Event().wait(.03)
        monkeypatch.setenv('PAYMENT_MOCK_URL',value.provider_url)
        # Existing legitimate source helper's Charge transport now uses the
        # actual B2 HTTP provider rather than its historical fixed outcome.
        monkeypatch.setattr(source_helpers,'outcome',charge_worker.provider_request)
        document(tmp_path/'schema.json',{'schema':value.schema,'database':target['database'],'port':target['port'],
            'system_identifier':target['system_identifier'],'revision':revision,
            'node_id':request.node.nodeid,'provider_pid':provider.pid,'provider_endpoint':value.provider_url,
            'retained':True,'fixture_provenance':'official roles/Alembic/grants/seed; current Simulator/API proof'})
        document(tmp_path/'interpreter.json',{'executable':value.python,'sha256':hashlib.sha256(Path(value.python).read_bytes()).hexdigest(),
            'dependency_path':str(ROOT/'.venv/Lib/site-packages'),'provider_pid':provider.pid})
        yield value
    finally:
        document(tmp_path/'observations.json',value.notes)
        if value.sim is not None:value.sim.close()
        for process in value.processes:
            if process.poll() is None:process.terminate();process.wait(timeout=10)
        stdout.close();stderr.close();value.client.__exit__(None,None,None)
        owner.engine.dispose();admin.dispose()


def eligible(case):
    swap,sim,customer,tech,ref=three_sources(case.client,case.environment,case.auth,case.path)
    case.sim=sim;response,_,_=decide(case.client,swap,tech,ref)
    assert response.status_code==200,response.json().get('code')
    case.swap=swap;case.customer=customer;case.tech=tech
    before=facts(case.client,swap);payment=before['payments'][0]
    case.payment=payment;case.before=before
    return '/v1/payments/'+str(payment['id'])+'/refund',{'expected_version':payment['version'],'reason':'B3 isolated mock verification'}


def intent(case):
    url,body=eligible(case);response=case.client.post(url,headers=headers(case.auth('admin')),json=body)
    assert response.status_code==202,response.json().get('code')
    case.refund=response.json()
    table=case.db.table('outbox_messages')
    with case.db.sessions() as session:
        case.job=session.scalar(select(table.c.id).where(table.c.kind=='REFUND',table.c.aggregate_id==UUID(case.refund['id'])))
    return case.refund


def read(case,name):
    table=case.db.table(name)
    with case.db.sessions() as session:return [dict(r) for r in session.execute(select(table)).mappings()]


def protected_unchanged(case):
    after=facts(case.client,case.swap)
    for name in ('payments','batteries','resource_reservations'):assert after[name]==case.before[name],name
    assert len(after['resource_reservations'])==3 and all(r['released_at'] is None for r in after['resource_reservations'])
    with case.db.sessions() as session:
        swap=processing.assets.get_row(session,case.db,'swap_transactions',case.swap['id'])
        recovery=processing.recovery.case_for(session,case.db,case.swap['id'])
        assert swap['state']=='COMPENSATING' and recovery['old_pin_settled'] is False and recovery['new_pin_delivered']=='NO'
    case.notes['protected_payment_custody_three_holds']='unchanged'


def financial_effects(case):
    with closing(RefundLedger(Ledger(case.ledger)).connect()) as c:
        return c.execute('SELECT coalesce(sum(effect_count),0) FROM refund_masters').fetchone()[0]


def wait_due(case,job):
    deadline=time.monotonic()+7;box=case.db.table('outbox_messages')
    while True:
        with case.db.sessions() as session:due=session.scalar(select(box.c.next_attempt_at).where(box.c.id==job))
        if utcnow()>=due:return
        assert time.monotonic()<deadline,'Bounded actual scheduling wait expired';threading.Event().wait(.02)


def test_pg_catalog_permissions_and_default_off(case):
    from app.domain.refund_protocol import require_connected_database
    require_connected_database(case.db,case.settings)
    assert create_app(case.settings).state.refund_development is False
    with pytest.raises(ConfigNotReady):worker.tick(case.db)
    with case.db.sessions() as session:
        assert session.scalar(text('SELECT current_user'))=='doi_pin_runtime'
        assert not session.scalar(text("SELECT has_schema_privilege(current_user,current_schema(),'CREATE')"))
        assert not session.scalar(text("SELECT has_table_privilege(current_user,'refunds','DELETE')"))
        assert not session.scalar(text("SELECT has_column_privilege(current_user,'refunds','amount_minor','UPDATE')"))
        assert session.scalar(text("SELECT has_column_privilege(current_user,'refunds','state','UPDATE')"))
    for statement in ('CREATE TABLE forbidden_runtime_ddl(id integer)',"UPDATE audit_events SET action='forbidden'",
                      'UPDATE refunds SET amount_minor=1'):
        with pytest.raises(DBAPIError) as error:
            with case.db.sessions.begin() as session:session.execute(text(statement))
        assert error.value.orig.sqlstate=='42501'
    case.notes['runtime_negative_privileges']='42501 DDL/audit/money updates refused'


def test_pg_concurrent_claim_actual_wait_and_one_effect(case,monkeypatch):
    intent(case);held=threading.Event();release=threading.Event();pids={};guard=threading.Lock()
    original_lock=processing.lock_context;original_change=processing.change
    def lock(session,*args,**kwargs):
        pid=session.scalar(text('SELECT pg_backend_pid()'))
        with guard:pids[threading.current_thread().name]=pid
        return original_lock(session,*args,**kwargs)
    def change(session,db,context,state,**kwargs):
        result=original_change(session,db,context,state,**kwargs)
        if state=='PENDING' and not held.is_set():
            held.set();assert release.wait(3),'Bounded claim holder release timeout'
        return result
    monkeypatch.setattr(processing,'lock_context',lock);monkeypatch.setattr(processing,'change',change)
    samples=[]
    with ThreadPoolExecutor(max_workers=2,thread_name_prefix='b3-pg-claim') as pool:
        first=pool.submit(worker.process_one,case.db,case.job)
        try:
            assert held.wait(3)
            second=pool.submit(worker.process_one,case.db,case.job)
            deadline=time.monotonic()+1.5;observed=False
            while time.monotonic()<deadline:
                with case.admin.connect() as conn:
                    sample=[dict(r) for r in conn.execute(text("SELECT pid,wait_event_type,wait_event,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE datname=current_database() AND pid=ANY(:pids)"),{'pids':list(pids.values())}).mappings()]
                samples.extend(sample)
                if any(r['blockers'] and set(r['blockers']).intersection(pids.values()) for r in sample):observed=True;break
                threading.Event().wait(.01)
            case.notes['pg_wait_samples']=samples;assert observed,'Actual competing PostgreSQL wait not observed'
        finally:release.set()
        first.result(timeout=15);second.result(timeout=15)
    refund=read(case,'refunds')[0];assert refund['state']=='SUCCEEDED' and financial_effects(case)==1
    assert next(r for r in read(case,'outbox_messages') if r['id']==case.job)['attempts']==1
    case.notes['claim_pids']=pids;protected_unchanged(case)


def test_pg_api_rbac_idempotency_retry_and_guarded0011(case):
    # Ownership tested with an independently authenticated account.
    other,password=create_customer(case.client,case.auth('admin'))
    response=case.client.post('/v1/auth/login',json={'username':other['username'],'password':password});assert response.status_code==200
    other_headers={'Authorization':'Bearer '+response.json()['access_token']}
    url,body=eligible(case);admin=case.auth('admin');key=uuid4()
    for actor in (case.customer,case.tech):assert case.client.post(url,headers=headers(actor),json=body).status_code==403
    assert case.client.post(url,headers=headers(admin),json={**body,'amount_minor':1}).status_code==422
    assert case.client.post(url,headers=headers(admin),json={**body,'expected_version':False}).status_code==422
    assert case.client.post(url,headers=headers(admin),json={**body,'expected_version':body['expected_version']+1}).status_code==409
    response=case.client.post(url,headers=headers(admin,key),json=body);assert response.status_code==202,response.json().get('code')
    case.refund=response.json();assert case.refund['state']=='REQUESTED'
    assert case.client.post(url,headers=headers(admin,key),json=body).json()==case.refund
    assert case.client.post(url,headers=headers(admin,key),json={**body,'reason':'changed'}).status_code==409
    assert case.client.post(url,headers=headers(admin),json=body).status_code==409
    expected={'id','payment_id','requested_by','provider_key','provider_reference','state','amount_minor','verified_at','reason','version','created_at'}
    for actor in (admin,case.customer):
        response=case.client.get(url,headers=actor);assert response.status_code==200 and set(response.json())==expected
    assert case.client.get(url,headers=case.tech).status_code==403
    assert case.client.get(url,headers=other_headers).status_code==403
    reconcile='/v1/refunds/'+case.refund['id']+'/reconcile'
    assert case.client.post(reconcile,headers=headers(admin),json={'expected_version':1,'reason':'not yet'}).status_code==409
    worker.tick(case.db,development=True,settings=case.settings)
    refund=read(case,'refunds')[0];assert refund['state']=='FAILED'
    # The actual new trigger rejects FAILED->PENDING without fresh redemption.
    with pytest.raises(DBAPIError) as error:
        with case.db.sessions.begin() as session:
            session.execute(update(case.db.table('refunds')).where(case.db.table('refunds').c.id==refund['id']).values(state='PENDING',version=refund['version']+1))
    assert error.value.orig.sqlstate=='P0001'
    body2={'expected_version':refund['version'],'reason':'fresh Admin decision'};key2=uuid4()
    response=case.client.post(reconcile,headers=headers(admin,key2),json=body2)
    assert response.status_code==202,response.json().get('code')
    assert case.client.post(reconcile,headers=headers(admin,key2),json=body2).json()==response.json()
    worker.tick(case.db,development=True,settings=case.settings)  # Grant, not financial retry.
    assert len(read(case,'refund_retry_permissions'))==1 and not read(case,'refund_permit_redemptions')
    # B2 provider scenario remains failure: retry is legitimately consumed and
    # declined before PREPARED, with zero financial effects; no scenario rewrite.
    worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='FAILED' and len(read(case,'refund_permit_redemptions'))==1
    assert len(read(case,'refund_attempts'))==2 and financial_effects(case)==0
    case.notes['0011']='negative unpermitted transition refused; permitted actual claim committed'
    protected_unchanged(case)


def test_pg_lost_response_query_and_callback_inbox(case):
    intent(case);worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='UNKNOWN' and financial_effects(case)==1
    wait_due(case,case.job);worker.tick(case.db,development=True,settings=case.settings)
    refund=read(case,'refunds')[0];assert refund['state']=='SUCCEEDED'
    provider=RefundLedger(Ledger(case.ledger))
    assert deliver(provider,'http://127.0.0.1/v1/payment-events',client=case.client)==1
    assert deliver(provider,'http://127.0.0.1/v1/payment-events',client=case.client)==0
    with closing(provider.connect()) as conn:value=json.loads(conn.execute('SELECT payload FROM refund_callback_events').fetchone()[0])
    before=len(read(case,'payment_events'))
    bad={**value,'provider_event_id':str(uuid4()),'amount_minor':1}
    response=case.client.post('/v1/payment-events',headers={'X-Payment-Key':os.environ['PAYMENT_CALLBACK_KEY']},json=bad)
    assert response.status_code==409 and len(read(case,'payment_events'))==before
    assert financial_effects(case)==1 and read(case,'refunds')[0]==refund
    protected_unchanged(case)


@pytest.mark.parametrize('cause',['logout','new_boot'])
def test_pg_current_source_revocation_refuses_unclaimed_dispatch(case,cause):
    intent(case)
    if cause=='logout':assert case.client.post('/v1/auth/logout',headers=headers(case.tech)).status_code==200
    else:
        from simulators.device.main import Simulator
        transport=case.sim.http._transport;case.sim.close()
        case.sim=Simulator('S01',case.environment['keys']['S01'],ledger=case.path/'no_delivery.sqlite3',transport=transport,scenario='nack')
        case.sim.cycle()
        assert read(case,'refund_certificate_revocations')
    with pytest.raises(DomainError):worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='REQUESTED'
    box=next(r for r in read(case,'outbox_messages') if r['id']==case.job)
    assert box['attempts']==0 and financial_effects(case)==0
    case.notes['dispatch_refusal']=cause


@pytest.mark.parametrize('phase',['before_http','after_acceptance'])
def test_pg_actual_worker_process_crash_query_only_recovery(case,phase):
    intent(case);marker=case.path/'worker_crash.json'
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP') or k in
        ('DATABASE_URL','DATABASE_SCHEMA','PAYMENT_MOCK_URL','PAYMENT_SERVICE_KEY','PYTHON_DOTENV_DISABLED','PYTHONIOENCODING')}
    env.update(PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',PGAPPNAME='b3-owned-worker-'+uuid4().hex[:8])
    code="""import os,sys,json
from pathlib import Path
sys.path[:0]=[sys.argv[1],sys.argv[1]+'/services/backend',sys.argv[1]+'/.venv/Lib/site-packages']
from app.config import Settings
from app.infrastructure.db import Database
from app.domain.refund_protocol import require_connected_database
from app.workers import refund
from sqlalchemy import text
from uuid import UUID
settings=Settings.from_env();db=Database(settings);require_connected_database(db,settings)
with db.sessions() as s:pid=s.scalar(text('SELECT pg_backend_pid()'))
def crash(operation,payload):
 if sys.argv[4]=='after_acceptance':refund.provider_request(operation,payload)
 with Path(sys.argv[3]).open('x') as f:json.dump({'pid':os.getpid(),'parent_pid':os.getppid(),'executable':sys.executable,'pg_pid':pid,'phase':sys.argv[4],'operation':operation,'attempt_id':payload['command']['attempt_id']},f);f.flush();os.fsync(f.fileno())
 os._exit(91 if sys.argv[4]=='before_http' else 92)
refund.process_one(db,UUID(sys.argv[2]),crash)
"""
    with (case.path/'worker.stdout').open('xb') as out,(case.path/'worker.stderr').open('xb') as err:
        child=subprocess.Popen([case.python,'-I','-B','-c',code,str(ROOT),str(case.job),str(marker),phase],
            env=env,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        case.processes.append(child);exit_code=child.wait(timeout=25)
    assert exit_code==(91 if phase=='before_http' else 92) and marker.is_file()
    evidence=json.loads(marker.read_text());assert evidence['pid']==child.pid and evidence['operation']=='ATTEMPT_REFUND'
    assert evidence['parent_pid']==os.getpid() and Path(evidence['executable']).resolve()==Path(case.python)
    assert read(case,'refunds')[0]['state']=='PENDING'
    wait_due(case,case.job);worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']==('UNKNOWN' if phase=='before_http' else 'SUCCEEDED')
    assert financial_effects(case)==(0 if phase=='before_http' else 1)
    assert len(read(case,'refund_attempts'))==1
    case.notes['owned_worker']={**evidence,'exit_code':exit_code};protected_unchanged(case)


def test_pg_api_expired_certificate_retry_refuses_422(case):
    intent(case);worker.tick(case.db,development=True,settings=case.settings)
    refund=read(case,'refunds')[0];assert refund['state']=='FAILED'
    certificate=read(case,'refund_eligibility_certificates')[0]
    threading.Event().wait(max(0,(certificate['valid_until']-utcnow()).total_seconds())+.03)
    counts={name:len(read(case,name)) for name in ('outbox_messages','refund_attempts','refund_retry_permissions','refund_permit_redemptions','refund_certificate_redemptions')}
    response=case.client.post('/v1/refunds/'+str(refund['id'])+'/reconcile',headers=headers(case.auth('admin')),
        json={'expected_version':refund['version'],'reason':'Fresh proof required, never renew old timestamps'})
    assert (response.status_code,response.json()['code'])==(422,'REFUND_EVIDENCE_REQUIRED')
    assert {name:len(read(case,name)) for name in counts}==counts
    assert financial_effects(case)==0;protected_unchanged(case)
    case.notes['fresh_proof_continuation']='actual expired certificate refuses422; no automatic rebind/permit/attempt'


def test_pg_retry_succeeds_after_owned_provider_restart(case):
    intent(case);worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='FAILED' and financial_effects(case)==0
    old=case.processes[0];old.terminate();old.wait(timeout=10)
    argv=list(case.provider_command);argv[-1]='success'
    with (case.path/'provider_restart.stdout').open('xb') as out,(case.path/'provider_restart.stderr').open('xb') as err:
        restarted=subprocess.Popen(argv,env=case.provider_environment,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
    case.processes.append(restarted);deadline=time.monotonic()+10
    while True:
        assert restarted.poll() is None
        try:
            with httpx.Client(timeout=.5,trust_env=False) as http:response=http.get(case.provider_url+'/mock/v1/charges/'+str(uuid4()))
            if response.status_code==401:break
        except httpx.HTTPError:pass
        assert time.monotonic()<deadline;threading.Event().wait(.02)
    refund=read(case,'refunds')[0]
    response=case.client.post('/v1/refunds/'+str(refund['id'])+'/reconcile',headers=headers(case.auth('admin')),
        json={'expected_version':refund['version'],'reason':'Explicit canonical permitted retry after provider restart'})
    assert response.status_code==202,response.json().get('code')
    worker.tick(case.db,development=True,settings=case.settings)
    permission=read(case,'refund_retry_permissions')[0]
    # Negative boundary against the actual PG trigger. This invalid future
    # consumption is rejected/rolled back, never persisted as a timestamp fact.
    with pytest.raises(DBAPIError) as error:
        with case.db.sessions.begin() as session:
            session.execute(insert(case.db.table('refund_permit_redemptions')).values(permit_id=permission['id'],
                attempt_id=permission['attempt_id'],redeemed_at=permission['expires_at']))
    assert error.value.orig.sqlstate=='P0001' and not read(case,'refund_permit_redemptions')
    worker.tick(case.db,development=True,settings=case.settings)
    assert read(case,'refunds')[0]['state']=='SUCCEEDED' and financial_effects(case)==1
    assert len(read(case,'refund_attempts'))==2 and len(read(case,'refund_permit_redemptions'))==1
    case.notes['provider_restart']={'old_pid':old.pid,'new_pid':restarted.pid,'same_ledger':True,'explicit_mock_fault_change':'failure -> success'}
    case.notes['permit_expiry_boundary']='PG rejects redemption exactly at expires_at; legitimate consumption commits'
    protected_unchanged(case)
