"""S2-only non-business controls; run --noconftest, never provision fixtures."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from uuid import uuid4,UUID
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Denied
from tools.g6_business.s2_sources import verify
from app.domain.device import validate_event


def source_case():
    now=datetime.now(timezone.utc);boot,device,station,slot,pin,swap,command=[str(uuid4()) for _ in range(7)]
    slots=[dict(compartment_id=slot,door_state='CLOSED',present=True,observed_serial='STILL-HERE',battery_id=pin)]
    local=[];events=[]
    def emit(kind,payload,age,late=False):
        n=len(local);identity=str(uuid4());observed=now-timedelta(seconds=age)
        body=dict(event_id=identity,boot_id=boot,seq=n,kind=kind,observed_at=observed.isoformat(),payload=payload)
        if kind in ('DOOR','PRESENCE'):body.update(command_id=command,swap_id=swap,compartment_id=slot)
        if kind=='TELEMETRY':body.update(compartment_id=slot)
        at,digest=validate_event(body)
        local.append(dict(id=identity,body=body,sent=1,receipt=dict(event_id=identity,processing_state='REJECTED' if late else 'PROCESSED')))
        events.append(dict(id=UUID(identity),device_id=UUID(device),boot_id=UUID(boot),seq=n,kind=kind,
            payload=payload,payload_hash=digest,observed_at=at,received_at=now-timedelta(seconds=.4) if late else at+timedelta(milliseconds=10),
            processed_at=now-timedelta(seconds=.2),accepted=not late,processing_error='EVENT_STALE_OR_FUTURE' if late else None))
    # These are explicit synthetic contract-valid unit facts, not fixture proof.
    emit('SNAPSHOT',dict(slots=[{k:v for k,v in slots[0].items() if k!='battery_id'}],command_ledger=[]),60)
    emit('TELEMETRY',dict(battery_id=pin,soc=90,soh=95,temperature_c=25,fault_codes=[]),59)
    late_ids=[]
    for kind,door,present,serial,age in [('DOOR','OPEN',True,'DELIVERED',58.003),('PRESENCE','OPEN',False,None,58.002),('DOOR','CLOSED',False,None,58.001)]:
        emit(kind,dict(door_state=door,present=present,observed_serial=serial),age,True);late_ids.append(local[-1]['id'])
    emit('SNAPSHOT',dict(slots=[{k:v for k,v in slots[0].items() if k!='battery_id'}],command_ledger=[dict(command_id=command,status='EXECUTED')]),2)
    emit('TELEMETRY',dict(battery_id=pin,soc=90,soh=95,temperature_c=25,fault_codes=[]),1)
    dev=dict(id=UUID(device),boot_id=UUID(boot),station_id=UUID(station),enabled=True,last_received_at=now-timedelta(seconds=.99),last_seq=6)
    bms=[dict(battery_id=UUID(pin),event_id=events[-1]['id'],measured_at=events[-1]['observed_at'],received_at=events[-1]['received_at'],quality_ok=True)]
    cmd=dict(id=UUID(command),kind='OPEN_SUPPLY',state='UNKNOWN',created_at=now-timedelta(seconds=61),expires_at=now-timedelta(seconds=46),device_id=UUID(device),swap_id=UUID(swap),compartment_id=UUID(slot),payload=dict(expected_serial='DELIVERED'))
    lc=dict(status='EXECUTED',effects=1,body={k:str(cmd[k]) for k in ('id','device_id','swap_id','compartment_id')})
    lc['body'].update(kind='OPEN_SUPPLY',payload=cmd['payload'],expires_at=cmd['expires_at'].isoformat())
    import hashlib
    lc['hash']=hashlib.sha256(json.dumps(lc['body'],sort_keys=True).encode()).hexdigest()
    return [local,events,dev,slots,bms,now,late_ids,cmd,lc]


def test_exact_rejected_history_is_retained_not_positive():
    facts=source_case();result=verify(*facts)
    assert result['passed'] and result['rejected_history_is_not_positive_proof']
    assert result['late_rejected_ids']==facts[6] and len(result['event_ids'])==7
    # Original physical60 expired although pickup itself is less than60s old.
    assert 15<(facts[5]-facts[1][2]['observed_at']).total_seconds()<60


@pytest.mark.parametrize('fault',['gap','body','undeclared','wrong_error','not_processed','foreign_command','wrong_effects','wrong_refs','wrong_order','wrong_stage','before_deadline','stale_current','absent_bms','extra_bms'])
def test_source_refuses_exact_scope_violations(fault):
    f=source_case()
    if fault=='gap':f[0].pop(1);f[1].pop(1)
    elif fault=='body':f[0][2]['body']['payload']['present']=False
    elif fault=='undeclared':f[6].pop()
    elif fault=='wrong_error':f[1][2]['processing_error']='EVENT_OUT_OF_ORDER'
    elif fault=='not_processed':f[1][2]['processed_at']=None
    elif fault=='foreign_command':f[7]['id']=uuid4()
    elif fault=='wrong_effects':f[8]['effects']=0
    elif fault=='wrong_refs':f[8]['body']['swap_id']=str(uuid4())
    elif fault=='wrong_order':f[1][2]['kind']='PRESENCE'
    elif fault=='wrong_stage':f[7]['kind']='OPEN_RETURN'
    elif fault=='before_deadline':f[7]['created_at']=f[5]-timedelta(seconds=30)
    elif fault=='stale_current':f[2]['last_received_at']=f[5]-timedelta(seconds=16)
    elif fault=='absent_bms':f[4].clear()
    elif fault=='extra_bms':f[4].append({**f[4][0],'battery_id':uuid4()})
    with pytest.raises(Denied):verify(*f)


def test_canonical_dispatch_one_use_wrong_binding_and_restart_loss(tmp_path):
    from tools.g6_business.s1_dispatch import issue_dispatch,take_dispatch
    token=issue_dispatch(tmp_path)
    with pytest.raises(Denied):take_dispatch(tmp_path/'foreign',token)
    with pytest.raises(Denied):take_dispatch(tmp_path,token)
    with pytest.raises(Denied):take_dispatch(tmp_path,None)
    with pytest.raises(Denied):take_dispatch(tmp_path,object())
    token=issue_dispatch(tmp_path);take_dispatch(tmp_path,token)
    with pytest.raises(Denied):take_dispatch(tmp_path,token)


def test_actual_callback_signature_records_exact_transaction(tmp_path):
    from sqlalchemy.orm import Session
    from tools.g6_business.s2_x06 import install_hooks
    from app.application import assets
    import contextvars
    old=assets.station_lock;scope=contextvars.ContextVar('s2_control',default=None);records=[]
    try:
        install_hooks(tmp_path,'api0',records.append,scope)
        with Session() as s:
            s.info['s2_transaction']=dict(request_id='control',pg_pid=123,xid=456,pid=789)
            s.begin();s.commit();s.begin();s.rollback()
        assert [r['outcome'] for r in records]==['after_commit','after_rollback']
        assert all(r['request_id']=='control' and r['xid']==456 for r in records)
    finally:assets.station_lock=old


def test_source_binding_includes_actual_effect_and_contract_sources():
    from tools.g6_business.s2_profile import source_hashes
    hashes=source_hashes();keys={k.replace('\\','/') for k in hashes}
    assert 'simulators/device/main.py' in keys
    assert 'simulators/device/service.py' in keys
    assert 'doi-pin-giai-doan-2/contracts/openapi.yaml' in keys
    assert 'docs/implementation-contracts/P8-REF-0.1/README.md' in keys
    assert 'docs/implementation-contracts/P8-REC-0.3/README.md' in keys


@pytest.fixture(scope='module')
def readonly_interfaces(tmp_path_factory):
    from tools.g6_business.s2_x06 import Policy
    from tools.g6_business.adapter import Config
    from tools.g6_business.s1_vertical import read
    from psycopg import sql
    output=tmp_path_factory.mktemp('s2-interfaces')
    fixture=ROOT/'.local/s1-laptop/fixture12-20261204-17c2ecd29b18'
    d=read(fixture/'public.json')['config']
    config=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(v) for v in d['routes'])}).validate()
    assert config.target==(5449,'7712738307604140070','g6_laptop')
    (output/'S2_EXECUTION_MANIFEST.json').write_text(json.dumps(dict(index=1)))
    policy=Policy(output,config,read(fixture/'private_s1.json'),lambda e:None)
    native=policy.connect
    def checked(**params):
        connection=native(**params)
        assert (connection.info.host,connection.info.port,connection.info.dbname,connection.info.user)==('127.0.0.1',5449,'g6_laptop',config.role)
        assert connection.execute('SHOW transaction_read_only').fetchone()==('on',)
        return connection
    policy.connect=checked
    roles={role:str(identity) for identity,role in policy.query(sql.SQL('SELECT id,role FROM {}.users').format(sql.Identifier(config.schema)))}
    swap,=policy.query(sql.SQL('SELECT id,customer_id,station_id FROM {}.swap_transactions').format(sql.Identifier(config.schema)))
    payment,=policy.query(sql.SQL('SELECT id,version FROM {}.payments').format(sql.Identifier(config.schema)))
    op,=policy.query(sql.SQL('SELECT o.id,o.context_hash FROM {}.recovery_operations o JOIN {}.recovery_cases c ON c.operation_id=o.id').format(sql.Identifier(config.schema),sql.Identifier(config.schema)))
    def facts():
        result={}
        for table in ('swap_transactions','recovery_cases','recovery_operations','recovery_attestations','refunds','refund_attempts','refund_certificate_redemptions','outbox_messages','payments','resource_reservations','batteries','device_commands','audit_events','idempotency_records'):
            result[table]=policy.query(sql.SQL("SELECT count(*),md5(COALESCE(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) FROM {}.{} t").format(sql.Identifier(config.schema),sql.Identifier(table)))[0]
        return result
    before=facts()
    yield policy,roles,swap,payment,op
    after=facts();assert before==after
    (output/'READONLY_S2_INTERFACES.json').write_text(json.dumps(dict(passed=True,before=before,after=after,
        actor_edge='SYNTHETIC_ROLE_ONLY_NOT_SESSION_AUTHORIZATION',http_requests=0,sqlite_engine_opens=0,business_mutations=0)))


def test_new_scope_consumers_use_actual_psycopg_tuples(readonly_interfaces):
    policy,roles,swap,payment,op=readonly_interfaces
    assert all(type(row) is tuple for row in (swap,payment,op))
    assert isinstance(swap[0],UUID) and type(payment[1]) is int
    path='/v1/swaps/'+str(swap[0])+'/recovery/'
    # Authority edge is deliberately synthetic: no login/request/role mutation.
    actor=[roles['TECHNICIAN'],'TECHNICIAN',str(uuid4())];policy.actor=lambda h:actor
    body=dict(expected_version=1,note='Shape only',statement=dict(kind='TECHNICIAN_ATTEST',operation_id=str(op[0]),context_hash=op[1],actual_serial='SYNTHETIC',observation='CONFIRM'))
    assert policy.route('POST',path+'evidence',body,'synthetic')==actor
    body['statement']['context_hash']='0'*64
    with pytest.raises(Denied):policy.route('POST',path+'evidence',body,'synthetic')
    actor=[roles['CUSTOMER'],'CUSTOMER',str(uuid4())]
    confirm=dict(operation_id=str(op[0]),context_hash=op[1],confirm=True)
    assert policy.route('POST',path+'confirmations',confirm,'synthetic')==actor
    actor=[str(uuid4()),'CUSTOMER',str(uuid4())]
    with pytest.raises(Denied):policy.route('POST',path+'confirmations',confirm,'synthetic')


def test_new_admin_scope_actual_payment_and_denied_provider_route(readonly_interfaces):
    policy,roles,swap,payment,op=readonly_interfaces
    actor=[roles['ADMIN'],'ADMIN',str(uuid4())];policy.actor=lambda h:actor
    body=dict(expected_version=payment[1],reason='Shape only')
    assert policy.route('POST','/v1/payments/'+str(payment[0])+'/refund',body,'synthetic')==actor
    actor=[roles['TECHNICIAN'],'TECHNICIAN',str(uuid4())]
    with pytest.raises(Denied):policy.route('POST','/v1/payments/'+str(payment[0])+'/refund',body,'synthetic')
    import httpx
    request=httpx.Request('POST','http://127.0.0.1:'+str(policy.config.ports[2])+'/mock/v1/refunds',headers={'X-Service-Key':policy.private['payment_key']},json={})
    with pytest.raises(Denied):policy.http(request)  # No transport/network invoked.
