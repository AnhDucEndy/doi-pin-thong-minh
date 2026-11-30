"""Focused actual controller/transport oracles; no DB or business execution."""
from copy import deepcopy
from datetime import datetime,timezone
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business.s1_runner import Slice
from tools.g6_business.s1_responses import validate_response,transport_response
from tools.g6_business.s1_vertical import Policy,ledger_root,CONTINUATION_ORIGIN,read


def sample(kind):
    station,customer,swap=map(str,(uuid4(),uuid4(),uuid4()))
    if kind=='qr':return '/v1/qr-challenges',201,dict(station_id=station),dict(challenge_id=str(uuid4()),station_id=station,expires_at=datetime.now(timezone.utc).isoformat(),qr_token='A'*43)
    if kind=='verify':return '/v1/device/verifications',201,dict(method='QR',credential='synthetic-only'),dict(id=swap,station_id=station,customer_id=customer,version=1,state='VERIFIED')
    if kind in ('reserve','consent'):
        return '/v1/swaps/'+swap+'/'+kind,202 if kind=='consent' else 200,dict(expected_version=2),dict(id=swap,station_id=station,customer_id=customer,version=3,state='AWAITING_PAYMENT' if kind=='consent' else 'RESERVED')
    raise AssertionError(kind)


def controller(tmp_path,status,value):
    """The real Slice.request method, bounded in-memory HTTP transport only."""
    grants=tmp_path/'grants';grants.mkdir()
    def grant(*a):
        (grants/'request.json').write_text(json.dumps(dict(body_hash='hash',idem_hash='hash',actor=[])))
        return 'request'
    client=httpx.Client(base_url='http://127.0.0.1:18000',transport=httpx.MockTransport(lambda req:httpx.Response(status,json=value)))
    records=[]
    obj=SimpleNamespace(output=tmp_path,policy=SimpleNamespace(grant=grant),requests={},clients=[client],s=SimpleNamespace(record=records.append,check_required=lambda:None))
    return obj,client,records


@pytest.mark.parametrize('kind',['qr','verify','reserve','consent'])
@pytest.mark.parametrize('wrong_status',[False,True])
def test_actual_controller_exact_setup_status(tmp_path,kind,wrong_status):
    path,expected,body,value=sample(kind)
    obj,client,records=controller(tmp_path,500 if wrong_status else expected,value)
    try:
        if wrong_status:
            with pytest.raises(Denied,match='S1_HTTP'):Slice.request(obj,'POST',path,body,expected=expected)
        else:assert Slice.request(obj,'POST',path,body,expected=expected)[0]==value
        response_record=next(r for r in records if r['event']=='controller_response')
        assert response_record['status']==(500 if wrong_status else expected)
        assert not any(k in response_record for k in ('qr_token','credential','access_token'))
    finally:client.close()


@pytest.mark.parametrize('kind',['qr','verify','reserve','consent'])
def test_actual_controller_rejects_wrong_response(tmp_path,kind):
    path,expected,body,value=sample(kind)
    if kind=='qr':value['station_id']=str(uuid4())
    else:value['state']='NOT_THE_REQUIRED_STATE'
    obj,client,_=controller(tmp_path,expected,value)
    try:
        with pytest.raises(Denied):Slice.request(obj,'POST',path,body,expected=expected)
    finally:client.close()


@pytest.mark.parametrize('mutation',[
    lambda v:v.pop('qr_token'),lambda v:v.update(qr_token='bad'),
    lambda v:v.update(challenge_id='notuuid'),lambda v:v.update(expires_at='2026-01-01T00:00:00'),
    lambda v:v.update(unexpected='extra')])
def test_qr_strict_body(mutation):
    path,expected,body,value=sample('qr');mutation(value)
    with pytest.raises(Denied):validate_response('POST',path,expected,value,expected,body)


@pytest.mark.parametrize('mutation',[
    lambda v:v.update(id=str(uuid4())),lambda v:v.update(version=True),
    lambda v:v.update(version=4),lambda v:v.update(customer_id='bad')])
def test_swap_identity_version_negative(mutation):
    path,expected,body,value=sample('reserve');mutation(value)
    with pytest.raises(Denied):validate_response('POST',path,expected,value,expected,body)


def test_actual_router_status_contracts():
    from app.api import reservations,payments,recovery
    def dep():return None
    routers=[reservations.build_router(dep,dep,dep,dep),payments.build_router(dep,dep,dep,dep),recovery.build_router(dep,dep,dep)]
    actual={(method,r.path):r.status_code or 200 for router in routers for r in router.routes for method in r.methods}
    assert actual['POST','/v1/qr-challenges']==201
    assert actual['POST','/v1/device/verifications']==201
    assert actual['POST','/v1/swaps/{swap_id}/reserve']==200
    assert actual['POST','/v1/swaps/{swap_id}/consent']==202
    assert actual['POST','/v1/swaps/{swap_id}/recovery/evidence']==200
    assert actual['POST','/v1/device/recovery-observations']==202


@pytest.mark.parametrize('code',['VERSION_CONFLICT','RECONCILIATION_REQUIRED','INTERNAL_ERROR'])
def test_exact_race_refusal(code):
    if code=='VERSION_CONFLICT':assert validate_response('POST','/v1/swaps/owned/recovery/evidence',409,dict(code=code),409)['code']==code
    else:
        with pytest.raises(Denied):validate_response('POST','/v1/swaps/owned/recovery/evidence',409,dict(code=code),409)


@pytest.mark.parametrize('method',['POST','GET'])
@pytest.mark.parametrize('wrong',[False,True])
def test_actual_transport_mock_response_binding(method,wrong):
    key=str(uuid4());body=dict(payment_id=str(uuid4()),swap_id=str(uuid4()),provider_key=key,amount_minor=9000,currency='VND')
    path='/mock/v1/charges'+('/'+key if method=='GET' else '')
    value=dict(provider_key=str(uuid4()) if wrong else key,provider_reference='synthetic',result='SUCCEEDED',amount_minor=9000,currency='VND')
    req=httpx.Request(method,'http://127.0.0.1:18002'+path,json=body if method=='POST' else None)
    response=httpx.Response(202 if method=='POST' else 200,json=value)
    if wrong:
        with pytest.raises(Denied):transport_response(req,response)
    else:assert transport_response(req,response)==value


def test_transport_policy_validates_actual_payment_row_money():
    key=str(uuid4());req=httpx.Request('GET','http://127.0.0.1:18002/mock/v1/charges/'+key)
    value=dict(provider_key=key,provider_reference='synthetic',result='SUCCEEDED',amount_minor=9000,currency='VND')
    obj=SimpleNamespace(config=SimpleNamespace(ports=(18000,18001,18002),schema='owned'),query=lambda *a:[(9000,'VND')])
    Policy.response(obj,req,httpx.Response(200,json=value))
    value['amount_minor']=9001
    with pytest.raises(Denied,match='EXACT_MOCK_RESPONSE_MONEY'):Policy.response(obj,req,httpx.Response(200,json=value))


@pytest.mark.parametrize('path,value,status',[
    ('/v1/device/events',dict(event_id=str(uuid4()),duplicate=False,processing_state='QUEUED'),202),
    ('/v1/device/commands',dict(items=[],next_cursor=None),200),
    ('/v1/device/recovery-tasks',dict(items=[]),200),
    ('/v1/device/recovery-observations',dict(id=str(uuid4()),accepted=True,duplicate=False),202)])
def test_actual_transport_ingress_oracles(path,value,status):
    request=httpx.Request('POST' if status==202 else 'GET','http://127.0.0.1:18000'+path)
    assert transport_response(request,httpx.Response(status,json=value))==value
    with pytest.raises(Denied):transport_response(request,httpx.Response(500,json=value))


def test_continuation_adopts_only_exact_authoritative_ledger(tmp_path):
    from tools.g6_business.adapter import Config
    public=read(CONTINUATION_ORIGIN/'public.json');d=public['config']
    config=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(x) for x in d['routes'])})
    (tmp_path/'public.json').write_text(json.dumps(dict(continuation_origin=str(CONTINUATION_ORIGIN))))
    assert ledger_root(tmp_path,config)==CONTINUATION_ORIGIN/'ledgers'
    (tmp_path/'public.json').write_text(json.dumps(dict(continuation_origin=str(tmp_path))))
    with pytest.raises(Denied,match='EXACT_CONTINUATION_LEDGER'):ledger_root(tmp_path,config)


def test_actual_remaining_setup_both_201_arguments():
    from app.seed import demo_id
    import hashlib
    path,status,body,qr=sample('qr');qr['station_id']=str(demo_id('S01'))
    seen=[]
    class End(Exception):pass
    def request(method,path,body,headers,**kw):
        seen.append((path,kw.get('expected',200)))
        if len(seen)==2:raise End
        return qr,'request'
    obj=SimpleNamespace(tokens={'customer':{},'technician':{}},private={'device_keys':{'S01':'synthetic'}},request=request,
        rows=lambda *a,**k:[dict(token_hash=hashlib.sha256(qr['qr_token'].encode()).hexdigest(),consumed_at=None)])
    with pytest.raises(End):Slice.create_swap_charge(obj)
    assert seen==[('/v1/qr-challenges',201),('/v1/device/verifications',201)]
