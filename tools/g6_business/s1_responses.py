"""Exact reachable-slice HTTP oracles; reused by controller and actual transport."""
from datetime import datetime
from uuid import UUID
import re

from .adapter import require,Denied


def refund_public_projection(value):
    """Frozen public DTO; retain every field and timestamp precision."""
    from app.api.refunds import RefundView
    return RefundView.model_validate(value).model_dump(mode='json')


def refund_response_capture(method,path,status,value):
    """Only the public Refund DTO, never login bodies/headers/session secrets."""
    if method!='POST' or status!=202 or not re.fullmatch(r'/v1/payments/[a-f0-9-]{36}/refund',path):return None
    from app.api.refunds import RefundView
    from .s1_scope import body_hash
    return dict(method=method,path=path,status=status,source='ACTUAL_PARSED_HTTP_RESPONSE',
        response_sha256=body_hash(value),public_response={k:v for k,v in value.items() if k in RefundView.model_fields},
        redacted_extra_field_names=sorted(set(value)-set(RefundView.model_fields)))


def validate_response(method,path,status,value,expected,body=None):
    if isinstance(expected,tuple):
        require(expected in {(409,'VERSION_CONFLICT'),(409,'QUIESCENCE_REQUIRED'),(409,'RECOVERY_OPERATION_EXPIRED'),(422,'REFUND_EVIDENCE_REQUIRED')},'X05_ERROR_ORACLE')
        require(status==expected[0] and isinstance(value,dict) and value.get('code')==expected[1],'X05_EXPECTED_REFUSAL')
        return value
    require(status==expected,'S1_HTTP:'+str(status)+':'+str(value.get('code') if isinstance(value,dict) else None))
    require(isinstance(value,dict),'S1_RESPONSE_OBJECT')
    body=body or {}
    try:
        if path=='/health':require(value.get('status')=='ok' and value.get('database')=='connected' and str(value.get('postgresql_version','')).startswith('17.'),'HEALTH_RESPONSE')
        if status==409:
            require(value.get('code')=='VERSION_CONFLICT','EXACT_SUCCESSOR_REFUSAL');return value
        if path=='/v1/auth/login':
            from app.api.schemas import LoginResponse
            LoginResponse.model_validate(value)
        elif path=='/v1/qr-challenges':
            require(status==201 and set(value)=={'challenge_id','station_id','expires_at','qr_token'},'QR_RESPONSE_FIELDS')
            UUID(value['challenge_id']);UUID(value['station_id'])
            require(value['station_id']==body['station_id'] and isinstance(value['qr_token'],str) and bool(re.fullmatch('[A-Za-z0-9_-]{43}',value['qr_token']))
                and datetime.fromisoformat(value['expires_at'].replace('Z','+00:00')).tzinfo is not None,'QR_RESPONSE_BINDING')
        elif path=='/v1/device/verifications' or re.fullmatch(r'/v1/swaps/[a-f0-9-]{36}/(reserve|consent)',path):
            UUID(value['id']);UUID(value['customer_id']);UUID(value['station_id'])
            require(type(value['version']) is int and value['version']>=1,'SWAP_VERSION')
            state='VERIFIED' if path.endswith('verifications') else 'RESERVED' if path.endswith('reserve') else 'AWAITING_PAYMENT'
            require(value['state']==state,'SWAP_RESPONSE_STATE')
            if path.startswith('/v1/swaps/'):require(value['id']==path.split('/')[3],'EXACT_SWAP_ID')
            if 'expected_version' in body:require(value['version']==body['expected_version']+1,'EXACT_SETUP_VERSION')
        elif path.endswith('/recovery/confirmations'):
            require(status==201 and value['accepted'] is True and value['confirmed'] is body['confirm'],'X05_CONFIRMATION')
            require(value['operation_id']==body['operation_id'],'X05_CONFIRMATION_CONTEXT')
        elif re.fullmatch(r'/v1/payments/[a-f0-9-]{36}/refund',path):
            from app.api.refunds import RefundView
            RefundView.model_validate(value)
            require(status==202 and value['state']=='REQUESTED' and value['payment_id']==path.split('/')[3],'X05_REFUND_INTENT_ONLY')
        elif path.endswith('/recovery/evidence'):
            from app.api.no_delivery_schemas import P8NDNoDeliveryResponse
            P8NDNoDeliveryResponse.model_validate(value)
            require(value['operation']['purpose']=='VERIFY_NO_DELIVERY','READONLY_OPERATION')
        elif path.endswith('/recovery'):
            require(type(value['version']) is int and value['version']>=1 and type(value['old_pin_settled']) is bool,'RECOVERY_VIEW')
        elif path=='/v1/device/events':
            UUID(value['event_id']);require(type(value['duplicate']) is bool and value['processing_state'] in ('QUEUED','PROCESSED','REJECTED'),'EVENT_RECEIPT')
            if 'event_id' in body:require(value['event_id']==body['event_id'],'EVENT_RESPONSE_IDENTITY')
        elif path=='/v1/device/commands':
            require(isinstance(value['items'],list) and 'next_cursor' in value,'COMMAND_LIST')
        elif path=='/v1/device/recovery-tasks':
            from app.api.no_delivery_schemas import P8NDCompatibleTasks
            P8NDCompatibleTasks.model_validate(value)
        elif path=='/v1/device/recovery-observations':
            require(value['accepted'] is True and type(value['duplicate']) is bool,'ACCEPTED_INSPECTION');UUID(value['id'])
        elif path.startswith('/mock/v1/charges'):
            from app.api.payments import ProviderResult
            ProviderResult.model_validate(value)
            expected_key=body.get('provider_key') if method=='POST' else path.rsplit('/',1)[1]
            require(value['provider_key']==expected_key,'MOCK_PROVIDER_KEY')
            if method=='POST' and value['result']!='NOT_FOUND':require(value['amount_minor']==body['amount_minor'] and value['currency']==body['currency'],'MOCK_MONEY')
    except Denied:raise
    except (ValueError,KeyError,TypeError) as e:
        raise Denied('S1_RESPONSE_SCHEMA') from None
    return value


def transport_response(request,response):
    path=request.url.path
    require((request.method,path) in {('POST','/v1/device/events'),('POST','/v1/device/recovery-observations'),
        ('GET','/v1/device/commands'),('GET','/v1/device/recovery-tasks'),('GET','/health'),('POST','/mock/v1/charges')}
        or (request.method=='GET' and re.fullmatch(r'/mock/v1/charges/[a-f0-9-]{36}',path)),'RESPONSE_ROUTE')
    status=202 if path in ('/v1/device/events','/v1/device/recovery-observations') or (path=='/mock/v1/charges' and request.method=='POST') else 200
    try:value=response.json()
    except ValueError:raise Denied('S1_RESPONSE_JSON') from None
    import json
    body=json.loads(request.content) if request.content else {}
    return validate_response(request.method,path,response.status_code,value,status,body)
