"""Refund public projection oracle only; no business fixture or HTTP mutation."""
from copy import deepcopy
from uuid import uuid4
import hashlib
import json
import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business.s1_scope import body_hash
from tools.g6_business.s1_x05 import X05Slice
from tools.g6_business.s1_responses import refund_public_projection,refund_response_capture


@pytest.fixture
def binding():
    actor=str(uuid4());key=uuid4();payment=str(uuid4());path='/v1/payments/'+payment+'/refund'
    cache=dict(id=str(uuid4()),payment_id=payment,requested_by=actor,provider_key=str(uuid4()),provider_reference=None,
        state='REQUESTED',amount_minor=9000,verified_at=None,reason='synthetic',version=1,created_at='2026-12-03T03:46:55.181470+00:00')
    wire=refund_public_projection(cache)
    row=dict(principal=actor,route='POST '+path,key=key,request_hash='a'*64,response_status=202,
        response_body_sha256=body_hash(cache),response_projection_source_sha256=body_hash(cache),response_public_body_sha256=body_hash(wire))
    instance=object.__new__(X05Slice);instance.requests={'r':dict(actor=[actor,'ADMIN',str(uuid4())],path=path,body_hash='a'*64,key_hash=hashlib.sha256(str(key).encode()).hexdigest())}
    return instance,dict(idempotency_records=[]),dict(idempotency_records=[row]),wire,cache


def test_equivalent_utc_retains_timestamp_and_raw_cache_hash(binding):
    s,b,a,wire,cache=binding
    assert cache['created_at']!=wire['created_at'] and body_hash(cache)!=body_hash(wire)
    s.check_positive_idempotency(b,a,'r',wire,202)
    s.check_positive_idempotency(b,a,'r',cache,202)
    assert a['idempotency_records'][0]['response_body_sha256']==body_hash(cache)


@pytest.mark.parametrize('field,value',[
    ('created_at','2026-12-03T03:46:55.181471Z'),('verified_at','2026-12-03T03:46:55Z'),
    ('amount_minor',8000),('requested_by','11111111-1111-4111-8111-111111111111'),('version',2),('reason','other')])
def test_actual_timestamp_or_field_difference_is_rejected(binding,field,value):
    s,b,a,wire,_=binding;wire=deepcopy(wire);wire[field]=value
    with pytest.raises(Denied,match='X05_POSITIVE_IDEM_BINDING'):s.check_positive_idempotency(b,a,'r',wire,202)


@pytest.mark.parametrize('field',('principal','route','key','request_hash','response_status','response_body_sha256'))
def test_original_identity_and_raw_hash_guards_remain(binding,field):
    s,b,a,wire,_=binding;row=a['idempotency_records'][0]
    row[field]=uuid4() if field=='key' else 200 if field=='response_status' else 'wrong'
    with pytest.raises(Denied):s.check_positive_idempotency(b,a,'r',wire,202)


def test_capture_is_actual_public_response_only_before_oracle(binding):
    s,b,a,wire,_=binding;path=s.requests['r']['path'];value={**wire,'token':'synthetic-secret-not-retained'}
    record=refund_response_capture('POST',path,202,value)
    assert record['source']=='ACTUAL_PARSED_HTTP_RESPONSE' and record['public_response']==wire
    assert record['response_sha256']==body_hash(value) and record['redacted_extra_field_names']==['token']
    assert 'synthetic-secret-not-retained' not in json.dumps(record)
    with pytest.raises(ValueError):refund_public_projection(value)
    assert refund_response_capture('POST','/v1/auth/login',200,{'access_token':'synthetic'}) is None
    assert refund_response_capture('GET',path,202,wire) is None


def test_actual_request_captures_redacted_response_before_schema_refusal(binding,tmp_path):
    from types import SimpleNamespace
    from tools.g6_business.s1_runner import Slice
    s,_,_,wire,_=binding;path=s.requests['r']['path'];value={**wire,'token':'synthetic-secret-not-retained'}
    grants=tmp_path/'grants';grants.mkdir();(grants/'r.json').write_text(json.dumps(dict(body_hash='a'*64,idem_hash='b'*64,actor=['synthetic','ADMIN','session'])))
    instance=object.__new__(Slice);instance.output=tmp_path;instance.requests={}
    instance.s=SimpleNamespace(check_required=lambda:None,record=lambda v:None)
    instance.policy=SimpleNamespace(grant=lambda *a:'r')
    instance.clients=[SimpleNamespace(request=lambda *a,**kw:SimpleNamespace(status_code=202,json=lambda:value))]
    with pytest.raises(Denied,match='S1_RESPONSE_SCHEMA'):instance.request('POST',path,{},expected=202)
    capture=json.loads((tmp_path/'refund-public-response-r.json').read_text())
    assert capture['response_sha256']==body_hash(value) and capture['public_response']==wire
    assert 'synthetic-secret-not-retained' not in json.dumps(capture)
