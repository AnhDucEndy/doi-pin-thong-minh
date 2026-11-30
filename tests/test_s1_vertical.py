from pathlib import Path
from dataclasses import replace
import json
from uuid import uuid4

import httpx
import pytest

from tools.g6_business.adapter import Config,Denied
from tools.g6_business.native import database_parameters
from tools.g6_business.s1_vertical import Policy,writable_parameters

ROOT=Path(__file__).resolve().parents[1]


def config():
    return Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456',
        'doi_pin_g6_df268aa6e107','7712160968488140838',(18765,18766,18767),((18765,'GET','/health'),),profile='pc')


def test_write_policy_is_separate_from_readonly_integration():
    c=config();params=dict(host='127.0.0.1',port=5448,dbname=c.database,user=c.role,password='test-only-password')
    assert 'read_only=on' in database_parameters(c,'test-only-password','',params)[0]['options']
    assert 'read_only=off' in writable_parameters(c,'test-only-password','',params)[0]['options']
    for changes in ({'user':'postgres'},{'port':5433},{'dbname':'protected'},{'hostaddr':'::1'}):
        with pytest.raises(Denied):writable_parameters(c,'test-only-password','',{**params,**changes})
    with pytest.raises(Denied):writable_parameters(replace(c,role='doi_pin_runtime'),'test-only-password','',params)


def policy():
    out=ROOT/'.local/business_adapter_controls'/uuid4().hex;(out/'grants').mkdir(parents=True,exist_ok=False)
    return Policy(out,config(),dict(runtime_password='test-only-password',grant_key='test-only-grant',
        device_keys={'S01':'test-device-key'},passwords={'technician':'test-login-password'},payment_key='test-payment-key'),lambda e:None)


def test_exact_grant_and_tamper_refusal():
    p=policy();headers={};rid=p.grant('GET','/health',{},headers)
    h=httpx.Headers({'X-S1-Request-ID':rid})
    assert p.incoming('GET','/health','',{},h)==[]
    rid=p.grant('POST','/v1/auth/login',dict(username='technician',password='test-login-password'),{})
    h=httpx.Headers({'X-S1-Request-ID':rid})
    assert p.incoming('POST','/v1/auth/login','',dict(username='technician',password='test-login-password'),h)==[]
    with pytest.raises(Denied):p.incoming('POST','/v1/auth/login','',dict(username='technician',password='wrong'),h)
    packet=json.loads((p.output/'grants'/(rid+'.json')).read_text());packet['path']='/v1/payments/fake/refund'
    (p.output/'grants'/(rid+'.json')).write_text(json.dumps(packet))
    with pytest.raises(Denied):p.incoming('POST',packet['path'],'',{},h)


def test_device_and_query_scope():
    p=policy();headers=httpx.Headers({'X-Device-Key':'test-device-key'})
    assert p.incoming('GET','/v1/device/commands','limit=100',{},headers)==['DEVICE_S01']
    for method,path,query,body in [('GET','/v1/device/commands','limit=101',{}),
        ('POST','/v1/device/commands','limit=100',{}),('POST','/v1/device/recovery-observations','',{'protocol_version':'0.2'})]:
        with pytest.raises(Denied):p.incoming(method,path,query,body,headers)
    with pytest.raises(Denied):p.incoming('GET','/v1/device/recovery-tasks','',{},httpx.Headers({'X-Device-Key':'wrong'}))


@pytest.mark.parametrize('url',['http://127.0.0.1:5433/health','http://127.0.0.1:18767/mock/v1/refunds',
    'http://example.com:18765/health','http://localhost:18765/health','http://[::1]:18765/health',
    'http://127.0.0.1:18765/v1/payments/00000000-0000-0000-0000-000000000000/refund'])
def test_unowned_refund_requests_never_admitted(url):
    p=policy()
    with pytest.raises(Denied):p.http(httpx.Request('POST',url,json={}))


def test_parent_journal_concurrent_records_are_unique():
    from concurrent.futures import ThreadPoolExecutor
    from tools.g6_business.s1_runner import Processes
    out=ROOT/'.local/business_adapter_controls'/uuid4().hex;out.mkdir(parents=True,exist_ok=False)
    s=Processes(ROOT,out,config())
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i:s.record(dict(event='thread-control',identity=i)),range(40)))
    records=[json.loads(p.read_text()) for p in sorted(s.output.glob('event_*.json'))]
    assert len(records)==40 and {r['identity'] for r in records}==set(range(40))
    s.stop_monitor()


def test_close_failure_does_not_publish_success(monkeypatch):
    from types import SimpleNamespace
    from tools.g6_business.s1_runner import Slice
    out=ROOT/'.local/business_adapter_controls'/uuid4().hex;out.mkdir(parents=True,exist_ok=False)
    events=out/'events';events.mkdir()
    calls=[]
    def failure(*a):raise RuntimeError('expected graceful stop failure')
    fake=SimpleNamespace(output=out,config=config(),procs={'sim':'sim'},clients=[SimpleNamespace(close=lambda:calls.append('client_closed'))],
        s=SimpleNamespace(output=events,stop_integration=failure,terminate_remaining=lambda:calls.append('owned_terminated'),stop_monitor=lambda:None,
            abort_errors=[],abort_records=[],journal_failure=None,owned={},exits=set()))
    with pytest.raises(RuntimeError):Slice.close(fake,True)
    assert calls==['owned_terminated','client_closed']
    assert json.loads((out/'S1_PROCESS_LIFECYCLE.json').read_text())['success'] is False
