"""B2 private provider only; real isolated SQLite, no PostgreSQL/conftest."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from app.api.payments import ProviderChargeRequest
from app.application.identity import DomainError
from app.config import ConfigNotReady
from simulators.payment.main import Ledger,create_app
from simulators.payment.refunds import RefundLedger,PROTOCOL,BINDING,validator,digest


@pytest.fixture(autouse=True)
def private_test_environment(monkeypatch):
    monkeypatch.setenv('PAYMENT_SERVICE_KEY',secrets.token_urlsafe(36))
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED','1')


def setup_provider(tmp_path,scenario='success',charge_scenario='success'):
    charges=Ledger(tmp_path/'provider.sqlite3',charge_scenario)
    charge=ProviderChargeRequest(payment_id=uuid4(),swap_id=uuid4(),provider_key=uuid4(),amount_minor=9000,currency='VND')
    result=charges.charge(charge)
    body=dict(protocol_version=PROTOCOL,command='ATTEMPT_REFUND',payment_id=str(charge.payment_id),
        refund_id=str(uuid4()),provider_key=str(uuid4()),original_provider_reference=result['provider_reference'],
        amount_minor=9000,currency='VND',attempt_id=str(uuid4()),generation=0)
    return charges,RefundLedger(charges,scenario),body


def post(ledger,body):
    result=ledger.post(body,body.get('reconcile_request_id',body.get('attempt_id',body['provider_key'])),
        PROTOCOL if 'protocol_version' in body else None)
    assert validator('ProviderResponse').is_valid(result)
    return result


def status(ledger,body,**changes):
    context={**{k:body[k] for k in BINDING+('attempt_id','generation')},'mode':'STATUS',**changes}
    result=ledger.query(body['provider_key'],context,PROTOCOL)
    assert validator('ProviderResponse').is_valid(result)
    return result


def permission(body,receipt):
    return {**{k:body[k] for k in BINDING},'protocol_version':PROTOCOL,'command':'REQUEST_RETRY_PERMISSION',
        'reconcile_request_id':str(uuid4()),'prior_attempt_id':receipt['attempt_id'],
        'prior_generation':receipt['generation'],'no_effect_receipt_id':receipt['receipt_id']}


def retry(body,grant):
    return {**{k:body[k] for k in BINDING},'protocol_version':PROTOCOL,'command':'ATTEMPT_REFUND',
        'attempt_id':grant['attempt_id'],'generation':grant['generation'],'retry_permit_id':grant['permit_id']}


def rows(ledger,table):
    assert table in ('charges','refund_masters','refund_attempts','refund_permits','refund_http_requests',
        'refund_journal','refund_callback_events')
    with closing(ledger.connect()) as c:return [dict(r) for r in c.execute('SELECT * FROM '+table)]


def test_default_provider_not_activated_and_charge_contract_preserved(tmp_path):
    app=create_app(tmp_path/'disabled.sqlite3')
    with TestClient(app) as http:
        assert http.post('/mock/v1/refunds',json={}).status_code==404
        assert http.get('/mock/v1/refunds/'+str(uuid4())).status_code==404
    with closing(app.state.ledger.connect()) as c:
        assert not c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'refund_%'").fetchall()
    with pytest.raises(ConfigNotReady):create_app(enable_refunds=True)


def test_private_http_auth_negotiation_and_exact_schemas(tmp_path):
    charges,ledger,body=setup_provider(tmp_path)
    app=create_app(charges.path,enable_refunds=True)
    service={'X-Service-Key':os.environ['PAYMENT_SERVICE_KEY']}
    headers={**service,'X-Refund-Protocol':PROTOCOL,'Idempotency-Key':body['attempt_id']}
    with TestClient(app) as http:
        assert http.post('/mock/v1/refunds',json=body).status_code==401
        assert http.get('/mock/v1/refunds/'+body['provider_key']).status_code==401
        assert http.post('/mock/v1/refunds',headers={**headers,'X-Service-Key':'wrong'},json=body).status_code==401
        assert http.post('/mock/v1/refunds',headers={**headers,'Idempotency-Key':str(uuid4())},json=body).status_code==409
        assert http.post('/mock/v1/refunds',headers={k:v for k,v in headers.items() if k!='X-Refund-Protocol'},json=body).status_code==422
        assert http.post('/mock/v1/refunds',headers={**headers,'X-Refund-Protocol':'other'},json=body).status_code==422
        assert http.post('/mock/v1/refunds',headers=headers,json={**body,'certificate_id':str(uuid4())}).status_code==422
        result=http.post('/mock/v1/refunds',headers=headers,json=body)
        assert result.status_code==202 and result.json()['result']=='SUCCEEDED'
        assert validator('AttemptResult').is_valid(result.json())
        queried=http.get('/mock/v1/refunds/'+body['provider_key'],headers=service)
        assert validator('LegacyProviderResult').is_valid(queried.json())
        assert queried.json()['result']=='SUCCEEDED'
        context=RefundLedger.context(body)
        result=http.get('/mock/v1/refunds/'+body['provider_key'],headers={**service,'X-Refund-Protocol':PROTOCOL},params={'context':json.dumps(context)})
        assert result.status_code==200 and result.json()['effect_count']==1
        assert http.get('/mock/v1/refunds/'+body['provider_key'],headers=service,params={'context':json.dumps(context)}).status_code==422
        assert http.get('/mock/v1/refunds/'+body['provider_key'],headers={**service,'X-Refund-Protocol':PROTOCOL},params={'context':'not JSON'}).status_code==422


@pytest.mark.parametrize('change',[{'payment_id':str(uuid4())},{'original_provider_reference':'wrong'},
    {'amount_minor':1},{'amount_minor':9001},{'currency':'USD'},{'amount_minor':True},
    {'amount_minor':'9000'},{'generation':False},{'generation':1},{'retry_permit_id':str(uuid4())},
    {'desired_state':'SUCCEEDED'},{'protocol_version':'bad'}])
def test_binding_and_closed_wire_refuse_without_master_or_effect(tmp_path,change):
    _,ledger,body=setup_provider(tmp_path)
    with pytest.raises(DomainError):post(ledger,{**body,**change})
    assert rows(ledger,'refund_masters')==[] and rows(ledger,'refund_attempts')==[]


@pytest.mark.parametrize('charge_state',['failure','timeout'])
def test_unverified_original_charge_cannot_be_refunded(tmp_path,charge_state):
    _,ledger,body=setup_provider(tmp_path,charge_scenario=charge_state)
    with pytest.raises(DomainError) as e:post(ledger,body)
    assert e.value.code=='REFUND_RESULT_MISMATCH'
    assert not rows(ledger,'refund_masters')


def test_success_restart_duplicate_and_single_master_payment_binding(tmp_path):
    charges,ledger,body=setup_provider(tmp_path)
    charge_before=rows(ledger,'charges')
    result=post(ledger,body);restarted=RefundLedger(Ledger(charges.path),'failure')
    assert status(restarted,body)==result and post(restarted,body)==result
    assert rows(ledger,'charges')==charge_before
    assert len(rows(ledger,'refund_masters'))==len(rows(ledger,'refund_attempts'))==1
    assert rows(ledger,'refund_masters')[0]['effect_count']==1
    assert len(rows(ledger,'refund_callback_events'))==1
    event=json.loads(rows(ledger,'refund_callback_events')[0]['payload'])
    assert validator('RefundCallback').is_valid(event) and event['attempt_id']==body['attempt_id']
    for change in ({'refund_id':str(uuid4())},{'provider_key':str(uuid4()),'attempt_id':str(uuid4())},
                   {'amount_minor':1},{'attempt_id':str(uuid4())}):
        with pytest.raises(DomainError):post(restarted,{**body,**change})
    assert rows(ledger,'refund_masters')[0]['effect_count']==1


def test_legacy_generation_zero_replay_and_no_implicit_upgrade(tmp_path):
    charges,ledger,body=setup_provider(tmp_path,'failure')
    legacy={k:body[k] for k in BINDING}
    first=post(ledger,legacy);assert first['result']=='FAILED' and validator('LegacyProviderResult').is_valid(first)
    restarted=RefundLedger(Ledger(charges.path))
    assert post(restarted,legacy)==first
    receipt=json.loads(rows(ledger,'refund_attempts')[0]['receipt'])
    with pytest.raises(DomainError):post(restarted,permission(body,receipt))
    with pytest.raises(DomainError):post(restarted,body)
    assert rows(ledger,'refund_masters')[0]['mode']=='BASELINE'
    assert rows(ledger,'refund_masters')[0]['effect_count']==0


def test_failed_permit_canonical_successor_and_at_most_one_effect(tmp_path):
    charges,ledger,body=setup_provider(tmp_path,'failure');first=post(ledger,body)
    assert first['result']=='FAILED' and first['no_effect_receipt']['attempt_durably_denied'] is True
    request=permission(body,first['no_effect_receipt'])
    with ThreadPoolExecutor(max_workers=4) as pool:grants=list(pool.map(lambda _:post(ledger,request),range(4)))
    assert all(g==grants[0] for g in grants)
    grant=grants[0]['permit'];assert validator('RetryPermit').is_valid(grant)
    assert (datetime.fromisoformat(grant['expires_at'])-datetime.fromisoformat(grant['issued_at'])).total_seconds()==15
    assert grant['generation']==1 and grant['prior_attempt_id']==body['attempt_id']
    assert len(rows(ledger,'refund_permits'))==1 and len(rows(ledger,'refund_attempts'))==2
    command=retry(body,grant);restarted=RefundLedger(Ledger(charges.path),'success')
    for change in ({'attempt_id':str(uuid4())},{'retry_permit_id':str(uuid4())},{'generation':2}):
        with pytest.raises(DomainError):post(restarted,{**command,**change})
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:post(restarted,command),range(4)))
    assert all(r['result'] in ('UNKNOWN','SUCCEEDED') for r in results)
    final=status(restarted,command);assert final['result']=='SUCCEEDED' and final['effect_count']==1
    assert rows(ledger,'refund_permits')[0]['consumed_at'] is not None
    assert post(restarted,command)==final
    assert post(restarted,body)['result']=='FAILED'  # Historical attempt is not current master truth.
    assert restarted.query(body['provider_key'])['result']=='SUCCEEDED'
    assert rows(ledger,'refund_masters')[0]['effect_count']==1
    assert len(rows(ledger,'refund_callback_events'))==2
    with pytest.raises(DomainError):post(restarted,permission(command,first['no_effect_receipt']))


@pytest.mark.parametrize('scenario',['timeout','crash-after-prepare'])
def test_prepared_or_unknown_never_redispatches_or_seals_as_failed(tmp_path,scenario):
    charges,ledger,body=setup_provider(tmp_path,scenario)
    with pytest.raises(DomainError) as e:post(ledger,body)
    assert e.value.status==503
    restarted=RefundLedger(Ledger(charges.path),'success')
    assert post(restarted,body)['result']=='UNKNOWN'
    assert status(restarted,body)['result']=='UNKNOWN'
    reconcile=str(uuid4())
    assert status(restarted,body,mode='SEAL_UNACCEPTED',reconcile_request_id=reconcile)['result']=='UNKNOWN'
    with pytest.raises(DomainError):status(restarted,{**body,'attempt_id':str(uuid4())},mode='SEAL_UNACCEPTED',reconcile_request_id=reconcile)
    fake=dict(receipt_id=str(uuid4()),attempt_id=body['attempt_id'],generation=0)
    with pytest.raises(DomainError):post(restarted,permission(body,fake))
    assert rows(ledger,'refund_masters')[0]['effect_count']==0
    assert not rows(ledger,'refund_permits') and not rows(ledger,'refund_callback_events')


def test_missing_status_is_not_negative_and_explicit_seal_blocks_late_http(tmp_path):
    charges,ledger,body=setup_provider(tmp_path)
    assert status(ledger,body)['result']=='NOT_FOUND'
    assert rows(ledger,'refund_masters')==[]
    key=str(uuid4());sealed=status(ledger,body,mode='SEAL_UNACCEPTED',reconcile_request_id=key)
    assert sealed['result']=='FAILED' and sealed['phase']=='FINAL'
    assert validator('NoEffectReceipt').is_valid(sealed['no_effect_receipt'])
    assert status(ledger,body,mode='SEAL_UNACCEPTED',reconcile_request_id=key)==sealed
    restarted=RefundLedger(Ledger(charges.path))
    with pytest.raises(DomainError):post(restarted,body)
    assert rows(ledger,'refund_masters')[0]['effect_count']==0
    grant=post(restarted,permission(body,sealed['no_effect_receipt']))['permit']
    assert post(restarted,retry(body,grant))['result']=='SUCCEEDED'


def test_expired_permit_requires_actual_seal_not_renewal(tmp_path):
    charges,ledger,body=setup_provider(tmp_path,'failure');failed=post(ledger,body)
    request=permission(body,failed['no_effect_receipt']);grant=post(ledger,request)['permit']
    command=retry(body,grant)
    # Real provider clock and fixed15s transport TTL. No timestamp/ledger edits.
    remaining=datetime.fromisoformat(grant['expires_at']).timestamp()-time.time()
    time.sleep(max(0,remaining)+.03)
    restarted=RefundLedger(Ledger(charges.path))
    assert post(restarted,request)['permit']==grant
    with pytest.raises(DomainError) as e:post(restarted,command)
    assert e.value.code=='REFUND_PERMIT_EXPIRED'
    current=status(restarted,command);assert current['result']=='UNKNOWN' and current['phase']=='RESERVED'
    assert rows(ledger,'refund_permits')[0]['consumed_at'] is None
    sealed=status(restarted,command,mode='SEAL_UNACCEPTED',reconcile_request_id=str(uuid4()))
    assert sealed['result']=='FAILED'
    with pytest.raises(DomainError):post(restarted,command)
    next_grant=post(restarted,permission(command,sealed['no_effect_receipt']))['permit']
    assert next_grant['generation']==2 and next_grant['permit_id']!=grant['permit_id']
    assert post(restarted,retry(body,next_grant))['result']=='SUCCEEDED'
    assert rows(ledger,'refund_masters')[0]['effect_count']==1


def test_effect_receipt_callback_rollback_is_atomic(tmp_path,monkeypatch):
    charges,ledger,body=setup_provider(tmp_path)
    def unavailable(*a):raise DomainError(503,'TEST_CALLBACK_STORAGE_FAILURE')
    monkeypatch.setattr(ledger,'callback',unavailable)
    with pytest.raises(DomainError):post(ledger,body)
    assert rows(ledger,'refund_masters')[0]['effect_count']==0
    assert rows(ledger,'refund_attempts')[0]['phase']=='PREPARED'
    assert not rows(ledger,'refund_callback_events')
    assert not [r for r in rows(ledger,'refund_journal') if r['kind']=='EFFECT_COMMITTED']
    assert post(RefundLedger(Ledger(charges.path)),body)['result']=='UNKNOWN'


@pytest.mark.parametrize('iteration',range(3))
def test_actual_concurrent_prepare_vs_seal_has_no_conflicting_negative_effect(tmp_path,iteration):
    charges,ledger,body=setup_provider(tmp_path);other=RefundLedger(Ledger(charges.path))
    def attempt():
        try:return post(ledger,body)
        except DomainError as e:return {'refused':e.code}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(attempt)
        second=pool.submit(status,other,body,mode='SEAL_UNACCEPTED',reconcile_request_id=str(uuid4()))
        a,b=first.result(timeout=10),second.result(timeout=10)
    master=rows(ledger,'refund_masters')[0]
    assert master['effect_count'] in (0,1)
    if b['result']=='FAILED':assert master['effect_count']==0 and 'refused' in a
    if master['effect_count']==1:assert status(ledger,body)['result']=='SUCCEEDED' and b['result']!='FAILED'


def child_command():
    return '''import sys,json
sys.path[:0]=[sys.argv[1],sys.argv[1]+'/services/backend']
from simulators.payment.main import Ledger
from simulators.payment.refunds import RefundLedger,PROTOCOL
from app.application.identity import DomainError
body=json.loads(sys.stdin.read())
provider=RefundLedger(Ledger(sys.argv[2]),sys.argv[3],delay=30)
try: provider.post(body,body['attempt_id'],PROTOCOL)
except DomainError as e:
 if e.code!='MOCK_RESPONSE_LOST': raise
'''


def child_environment():
    value={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP')}
    value.update(PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
    return value


def test_actual_process_lost_response_and_restart_query(tmp_path):
    charges,ledger,body=setup_provider(tmp_path)
    command=[sys.executable,'-I','-B','-c',child_command(),str(ROOT),str(charges.path),'lost-response']
    result=subprocess.run(command,input=json.dumps(body),text=True,capture_output=True,env=child_environment(),timeout=20)
    assert result.returncode==0,result.stderr
    restarted=RefundLedger(Ledger(charges.path))
    final=status(restarted,body);assert final['result']=='SUCCEEDED' and final['effect_count']==1
    assert post(restarted,body)==final and len(rows(ledger,'refund_callback_events'))==1


def test_actual_process_killed_after_prepared_never_reexecutes(tmp_path):
    charges,ledger,body=setup_provider(tmp_path)
    command=[sys.executable,'-I','-B','-c',child_command(),str(ROOT),str(charges.path),'delayed']
    with (tmp_path/'child.stdout').open('xb') as stdout,(tmp_path/'child.stderr').open('xb') as stderr:
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=stdout,stderr=stderr,env=child_environment())
        try:
            process.stdin.write(json.dumps(body).encode());process.stdin.close()
            deadline=time.monotonic()+10
            while not rows(ledger,'refund_attempts'):
                assert process.poll() is None and time.monotonic()<deadline
                time.sleep(.01)
            assert rows(ledger,'refund_attempts')[0]['phase']=='PREPARED'
            process.terminate();process.wait(timeout=5)
        finally:
            if process.poll() is None:process.terminate();process.wait(timeout=5)
    restarted=RefundLedger(Ledger(charges.path))
    assert status(restarted,body)['result']=='UNKNOWN'
    assert post(restarted,body)['result']=='UNKNOWN'
    assert status(restarted,body,mode='SEAL_UNACCEPTED',reconcile_request_id=str(uuid4()))['result']=='UNKNOWN'
    assert rows(ledger,'refund_masters')[0]['effect_count']==0 and not rows(ledger,'refund_callback_events')


@pytest.mark.parametrize('scenario',['success','failure','timeout','lost-response','delayed'])
def test_original_charge_api_compatibility(tmp_path,scenario):
    charge=ProviderChargeRequest(payment_id=uuid4(),swap_id=uuid4(),provider_key=uuid4(),amount_minor=9000,currency='VND')
    path=tmp_path/'compat.sqlite3';app=create_app(path,scenario,delay=0,enable_refunds=True)
    headers={'X-Service-Key':os.environ['PAYMENT_SERVICE_KEY'],'Idempotency-Key':str(charge.provider_key)}
    with TestClient(app) as http:
        for _ in range(2):
            response=http.post('/mock/v1/charges',headers=headers,json=charge.model_dump(mode='json'))
            assert response.status_code==(503 if scenario=='lost-response' else 202)
            if response.status_code==202:assert validator('LegacyProviderResult').is_valid(response.json())
        assert http.post('/mock/v1/charges',headers=headers,json={**charge.model_dump(mode='json'),'amount_minor':1}).status_code==409
    result=Ledger(path).query(charge.provider_key)
    assert result['result']==('FAILED' if scenario=='failure' else 'PENDING' if scenario=='timeout' else 'SUCCEEDED')
    assert len(rows(app.state.refunds,'charges'))==1 and not rows(app.state.refunds,'refund_masters')
