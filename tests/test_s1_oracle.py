"""Negative controls for the actual snapshot oracle, not concurrency evidence."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib
from uuid import uuid4

import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business.s1_oracle import assert_race,assert_handover
from tools.g6_business.s1_scope import body_hash


def snapshots():
    now=datetime.now(timezone.utc);old,new,swap,case,actor,key,lkey=map(str,[uuid4() for _ in range(7)])
    before={n:[] for n in ('recovery_cases','swap_transactions','recovery_operations','recovery_attestations',
        'refund_eligibility_certificates','refund_certificate_redemptions','refund_certificate_revocations','refunds',
        'refund_attempts','outbox_messages','audit_events','idempotency_records','batteries','payments','resource_reservations','devices')}
    before['recovery_cases']=[dict(id=case,swap_id=swap,version=7,operation_id=old,old_pin_settled=False)]
    before['swap_transactions']=[dict(id=swap,version=4)]
    before['recovery_operations']=[dict(id=old,context_hash='old-hash',context={'operation_id':old},cancelled_at=None,consumed_at=None)]
    before['payments']=[dict(state='SUCCEEDED')];before['resource_reservations']=[{'id':str(i)} for i in range(3)]
    before['ledger']=dict(commands=[['cmd',0]],service_operations=[],recovery_action_ledger=[],recovery_station_fence=[[1,old,'boot','ACTIVE']],
        nd_denials=[['FUTURE','*',old]],nd_receipts=[[old,'immutable-packet']],nd_journal=[[1,'original']],recovery_local_identity=[[1,'ledger']])
    before['ledger_columns']=dict(commands=['id','effects'],service_operations=['id','effects'],recovery_station_fence=['generation','operation_id','boot_id','state'],nd_receipts=['operation_id','packet'])
    before['charges']=[['provider','payment',swap,'hash','reference',9000,'VND','SUCCEEDED',None]]
    after=deepcopy(before);after['recovery_cases'][0].update(version=8,operation_id=new)
    after['recovery_operations'][0]['cancelled_at']=now
    after['recovery_operations'].append(dict(id=new,context_hash='new-hash',context={'operation_id':new,'predecessor_id':old,'predecessor_context_hash':'old-hash'},
        supersedes_id=old,base_case_version=7,base_swap_version=4,created_at=now,expires_at=now+timedelta(seconds=120),cancelled_at=None,consumed_at=None))
    winner=dict(version=8,operation={'operation_id':new})
    request=dict(actor=[actor,'TECHNICIAN','session'],path='/v1/swaps/'+swap+'/recovery/evidence',body_hash='bodyhash',key_hash=hashlib.sha256(key.encode()).hexdigest())
    loser={**request,'key_hash':hashlib.sha256(lkey.encode()).hexdigest()}
    after['idempotency_records']=[dict(principal=actor,route='POST '+request['path'],key=key,request_hash='bodyhash',response_status=200,response_body_sha256=body_hash(winner))]
    after['audit_events']=[dict(id='audit',action='ND_SUCCESSOR_LINKED',actor_id=actor,correlation_id=swap,
        before_data=dict(case=deepcopy(before['recovery_cases'][0]),operations={old:{}}),
        after_data=dict(case=deepcopy(after['recovery_cases'][0]),operations={old:{},new:{}},references={'operation_id':new}))]
    return before,after,old,new,winner,request,loser


def test_positive_snapshot_oracle():
    b,a,old,new,w,r,l=snapshots()
    assert assert_race(b,a,old,w,r,l)['case_version_after']==8


@pytest.mark.parametrize('mutation',[
    lambda a:a['recovery_cases'][0].update(version=9),
    lambda a:a['recovery_operations'][1].update(cancelled_at='cancelled'),
    lambda a:a['recovery_operations'][1].update(expires_at=a['recovery_operations'][1]['created_at']+timedelta(seconds=121)),
    lambda a:a['audit_events'][0]['after_data']['case'].update(version=9),
    lambda a:a['audit_events'][0]['after_data']['references'].update(operation_id='wrong'),
    lambda a:a['idempotency_records'][0].update(request_hash='wrong'),
    lambda a:a['idempotency_records'][0].update(response_body_sha256='wrong'),
    lambda a:a['ledger']['commands'][0].__setitem__(1,1),
    lambda a:a['charges'].append(['extra']),
    lambda a:a['refunds'].append({'id':'unauthorized'})])
def test_negative_snapshot_oracle(mutation):
    b,a,old,new,w,r,l=snapshots();mutation(a)
    with pytest.raises(Denied):assert_race(b,a,old,w,r,l)


def handover():
    _,b,old,new,*_=snapshots();a=deepcopy(b)
    a['ledger']['recovery_station_fence']=[[1,old,'boot','CLOSED'],[2,new,'boot','ACTIVE']]
    a['ledger']['nd_receipts'].append([new,'new-packet']);a['ledger']['nd_journal'].append([2,'handover'])
    a['recovery_cases'][0]['version']+=1
    return b,a,old,new


def test_handover_assertions_and_denial_loss():
    b,a,old,new=handover();assert assert_handover(b,a,old,new)['receipts']==2
    a['ledger']['nd_denials']=[]
    with pytest.raises(Denied,match='PERMANENT_DENIAL_UNION'):assert_handover(b,a,old,new)


def test_handover_boot_and_prefix_cannot_be_fabricated():
    b,a,old,new=handover();a['ledger']['recovery_station_fence'][1][2]='differentboot'
    with pytest.raises(Denied,match='ACTUAL_BOOT_LINEAGE'):assert_handover(b,a,old,new)
    b,a,old,new=handover();a['ledger']['nd_journal'][0][1]='changed'
    with pytest.raises(Denied,match='JOURNAL_PREFIX_PRESERVED'):assert_handover(b,a,old,new)
