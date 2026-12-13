"""P8-COMP-0.1, isolated PostgreSQL and actual Simulator/B2 model."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from contextlib import closing
from datetime import datetime, timedelta
import sqlite3
import time
from uuid import uuid4
from unittest.mock import patch

import pytest
from test_phase8b_b34_postgres import case, intent, read, financial_effects, worker, headers
from test_phase1 import create_customer
from test_phase5 import verified, reserve
from test_phase6 import consent
from app.application import compensation as comp, swaps
from app.domain.recovery import canonical_hash
from simulators.device.compensation import perform
from simulators.device.service import perform as submit
from fastapi.encoders import jsonable_encoder
from simulators.device.main import Simulator
from simulators.device.recovery_fence import active
from simulators.device.recovery_reconciliation import deny_guard


def accepted_history(case):
    # OPEN_RETURN succeeds normally. Only the subsequent supply command is NACKed.
    original=Simulator.cycle
    def cycle(sim):
        sim.scenario='physical'
        result=original(sim)
        if read(case,'swap_transactions'):
            if read(case,'swap_transactions')[0]['state']=='AWAITING_RETURN':swaps.tick(case.db)
            assert read(case,'swap_transactions')[0]['state']=='RETURN_ACCEPTED'
            swaps.tick(case.db)
            assert read(case,'swap_transactions')[0]['state']=='AWAITING_PICKUP'
            sim.scenario='nack'
            original(sim)
        return result
    with patch.object(Simulator,'cycle',cycle):
        intent(case)


def charge_rows(case):
    with closing(sqlite3.connect(case.ledger.as_uri()+'?mode=ro',uri=True)) as ledger:
        return ledger.execute('SELECT * FROM charges ORDER BY provider_key').fetchall()


@pytest.mark.parametrize('returning,scenario',[
    (False,'success'),(True,'success'),(True,'revoke'),(True,'stale-post'),(False,'expiry'),
    (True,'stale-pre')],
    ids=['possession','return','revoked-owner-before-return','stale-after-return','expiry','expired-return-permission'])
def test_compensation(case,returning,scenario):
    if returning:accepted_history(case)
    else:intent(case)
    sim=case.sim;client=case.client;tech=case.tech;customer=case.customer
    swap=read(case,'swap_transactions')[0]
    url='/v1/swaps/'+str(swap['id'])+'/recovery'
    device={'X-Device-Key':case.environment['keys']['S01']}
    def original_swap():
        return next(s for s in read(case,'swap_transactions') if s['id']==swap['id'])
    def versions():
        return dict(protocol_version=comp.PROTOCOL,expected_version=read(case,'recovery_cases')[0]['version'],
                    swap_version=original_swap()['version'],refund_version=read(case,'refunds')[0]['version'])
    def send(path,body,status=200,actor=tech):
        result=client.post(url+path,json=body,headers=headers(actor))
        assert result.status_code==status,(result.status_code,result.json().get('code'))
        return result.json()
    def task():
        return sim.http.get('/v1/device/recovery-tasks').json()['items'][0]
    def observe(packet,status=202):
        result=client.post('/v1/device/recovery-observations',headers=device,json=packet)
        assert result.status_code==status,(result.status_code,result.json().get('code'))
        return result.json()
    begin='BEGIN_OLD_RETURN' if returning else 'BEGIN_OLD_POSSESSION'
    send('/evidence',dict(versions(),action=begin),409)
    worker.tick(case.db,development=True,settings=case.settings)
    assert financial_effects(case)==1
    money={name:read(case,name) for name in ('payments','refunds','refund_attempts')}
    charges=charge_rows(case)
    assert len(charges)==1
    commands=read(case,'device_commands')
    supply=next(s for s in sim.slots() if s['compartment_id']==str(swap['supply_compartment_id']))
    assert client.get(url,headers=tech).json()['compensation_versions']=={
        k:v for k,v in versions().items() if k!='protocol_version'}
    send('/evidence',dict(versions(),action='BEGIN_OLD_POSSESSION' if returning else 'BEGIN_OLD_RETURN'),409)
    if scenario=='success':
        other,password=create_customer(client,case.auth('admin'))
        login=client.post('/v1/auth/login',json={'username':other['username'],'password':password})
        assert login.status_code==200
        competitor={'Authorization':'Bearer '+login.json()['access_token']}
        pending=verified(client,case.environment,competitor)
        assert pending['state']=='VERIFIED'
    initial=send('/evidence',dict(versions(),action=begin))
    op=read(case,'compensation_operations')[0]
    assert op['expires_at']-op['created_at']==timedelta(seconds=120)
    link={k:initial[k] for k in ('operation_id','context_hash')}
    def finalize():
        return dict(versions(),**link,action='FINALIZE_COMPENSATION',resolution_note='Verified old battery')
    send('/settle',finalize(),422)
    for post in range(1+int(returning)):
        if post:
            send('/settle',finalize(),422)
            send('/evidence',dict(versions(),**link,action='AUTHORIZE_OLD_RETURN'))
        t=task()
        assert t['effect_allowed']==bool(post)
        if post and scenario in ('revoke','stale-pre'):
            import httpx
            slots=sim.slots()
            if scenario=='revoke':
                assert client.post('/v1/auth/logout',headers=headers(customer)).status_code==200
            else:
                until=datetime.fromisoformat(t['valid_until'])
                time.sleep(max(0,(until-comp.utcnow()).total_seconds())+.05)
            with pytest.raises(httpx.HTTPStatusError) as refused:
                perform(sim,t,technician_token=tech['Authorization'].split()[1])
            error=refused.value.response
            expected=(401,'SESSION_REVOKED') if scenario=='revoke' else (422,'EVENT_STALE')
            assert (error.status_code,error.json()['code'])==expected
            case.notes['refused_before_effect']=expected
            assert not sim.conn.execute("SELECT 1 FROM compensation_receipts WHERE kind='COMPENSATION_RETURN'").fetchone()
            assert charge_rows(case)==charges and commands==read(case,'device_commands')
            assert sim.slots()==slots and active(sim.conn)
            assert not read(case,'compensation_finalizations')
            assert len([h for h in read(case,'resource_reservations') if not h['released_at']])==3
            assert financial_effects(case)==1
            return
        packet=perform(sim,t,technician_token=tech['Authorization'].split()[1])
        assert perform(sim,t)==packet
        assert packet['effect_count_delta']==post
        assert packet['old_possession']['serial']==initial['old_serial']
        assert packet['old_possession']['customer_id']==str(swap['customer_id'])
        assert packet['return_slot_empty']==(not returning or bool(post))
        assert supply in sim.slots()
        if not post:
            for field,value in [('serial','wrong'),('customer_id',str(uuid4()))]:
                bad=deepcopy(packet);bad['old_possession'][field]=value;bad['event_id']=str(uuid4())
                observe(bad,422)
            bad=deepcopy(packet);bad['no_delivery']['quiescence']['fence_generation']+=1
            bad['event_id']=str(uuid4());observe(bad,422)
        assert submit(sim,t,technician_token=tech['Authorization'].split()[1])==t['task_kind']
        receipt=observe(packet)
        assert observe(packet)['duplicate']
        ref=dict(protocol_version=comp.PROTOCOL,**link,receipt_id=receipt['id'],receipt_hash=canonical_hash(packet),confirm=True)
        projection=client.get(url.removesuffix('/recovery'),headers=customer).json()['compensation_confirmation']
        assert projection['receipt_id']==receipt['id'] and projection['confirmed'] is None
        assert projection['stage']==('POST' if post else 'PRE' if returning else 'POSSESSION')
        send('/evidence',dict(ref,expected_version=versions()['expected_version'],action='ATTEST_OLD_POSSESSION'))
        send('/confirmations',ref,201,customer)
        send('/confirmations',ref,409,customer)
    body=finalize()
    pre=datetime.fromisoformat(packet['no_delivery']['observed_at'])
    def verify_effects():
        assert charge_rows(case)==charges and financial_effects(case)==1
        assert all(read(case,k)==v for k,v in money.items())
        assert commands==read(case,'device_commands') and supply in sim.slots()
        assert sim.conn.execute("SELECT count(*) FROM compensation_receipts WHERE kind='COMPENSATION_RETURN'").fetchone()[0]==int(returning)
        assert sim.conn.execute('SELECT customer_id FROM service_positions WHERE serial=?',
                                (initial['old_serial'],)).fetchone()[0]==str(swap['customer_id'])
    if scenario in ('stale-post','expiry'):
        until=datetime.fromisoformat(packet['observed_at'])+timedelta(seconds=15)
        time.sleep(max(0,(until-comp.utcnow()).total_seconds())+.05)
        assert send('/settle',body,422)['code']=='EVENT_STALE'
        case.notes['stale_age_seconds']=(comp.utcnow()-until).total_seconds()+15
        if scenario=='expiry':
            time.sleep(max(0,(op['expires_at']-comp.utcnow()).total_seconds())+.05)
            assert send('/settle',body,409)['code']=='RECOVERY_OPERATION_EXPIRED'
            assert sim.http.get('/v1/device/recovery-tasks').json()=={'items':[]}
            case.notes['expired_age_seconds']=(comp.utcnow()-op['created_at']).total_seconds()
        assert active(sim.conn) and not read(case,'compensation_finalizations')
        assert read(case,'swap_transactions')[0]['state']=='COMPENSATING'
        assert len([h for h in read(case,'resource_reservations') if not h['released_at']])==3
        verify_effects()
        return
    send('/settle',body,403,case.auth('admin'))
    for key in ('expected_version','swap_version','refund_version'):
        send('/settle',{**body,key:body[key]+1},409)
    before={name:read(case,name) for name in ('resource_reservations','recovery_cases','swap_transactions','compensation_finalizations','batteries')}
    with patch.object(comp,'audit',side_effect=RuntimeError('audit rollback')):
        with pytest.raises(RuntimeError,match='audit rollback'):send('/settle',body)
    assert all(read(case,k)==v for k,v in before.items())
    keys=[headers(tech),headers(tech)]
    def close(h):return client.post(url+'/settle',headers=h,json=body)
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(close,keys))
    assert sorted(r.status_code for r in results)==[200,409]
    winner=next(i for i,r in enumerate(results) if r.status_code==200)
    assert close(keys[winner]).json()==results[winner].json()
    current=original_swap();recovery=read(case,'recovery_cases')[0]
    assert current['state']=='CLOSED_COMPENSATED' and current['closed_at'] and current['version']==body['swap_version']+1
    age=(current['closed_at']-pre).total_seconds()
    assert 0<=age<15
    case.notes['pre_age_at_settle_s']=age
    case.notes['last_receipt_age_at_settle_s']=(current['closed_at']-datetime.fromisoformat(packet['observed_at'])).total_seconds()
    assert recovery['state']=='RESOLVED' and recovery['version']==body['expected_version']+1
    assert recovery['old_pin_settled'] and recovery['new_pin_delivered']=='NO'
    holds=read(case,'resource_reservations')
    assert len(holds)==3 and all(h['released_at']==current['closed_at'] for h in holds)
    assert sum(a['action']=='COMPENSATION_FINALIZED' for a in read(case,'audit_events'))==1
    assert active(sim.conn)
    qr=client.post('/v1/qr-challenges',headers=headers(customer),json={'station_id':str(swap['station_id'])})
    assert qr.status_code==201
    def verify_next():
        return client.post('/v1/device/verifications',headers=headers(device),
                           json={'method':'QR','credential':qr.json()['qr_token']})
    def blocked():
        result=verify_next()
        assert result.status_code==409 and result.json()['code']=='RECOVERY_FENCE_CONFLICT'
        assert len(read(case,'swap_transactions'))==2
        result=reserve(client,competitor,pending)
        assert result.status_code==409 and result.json()['code']=='RECOVERY_FENCE_CONFLICT'
        # This account has no reservation. No manufactured quote or physical facts.
        result=consent(client,competitor,dict(pending,amount_minor=swap['amount_minor'],currency=swap['currency']))
        assert result.status_code==409 and result.json()['code']=='STATE_CONFLICT'
        assert read(case,'resource_reservations')==holds
        assert not any(str(p['swap_id'])==pending['id'] for p in read(case,'payments'))
    blocked()
    terminal=task()
    ack=perform(sim,terminal)
    assert not active(sim.conn)
    blocked()
    bad=dict(ack,finalization_hash='0'*64)
    observe(bad,422)
    premature=dict(ack,observed_at=(current['closed_at']-timedelta(milliseconds=1)).isoformat())
    assert observe(premature,422)['code']=='EVENT_OUT_OF_ORDER'
    blocked()
    assert submit(sim,terminal,technician_token=tech['Authorization'].split()[1])=='COMPENSATION_COMMITTED'
    observe(ack)
    assert observe(ack)['duplicate']
    result=reserve(client,competitor,pending)
    assert result.status_code==422 and result.json()['code']=='CUSTOMER_BATTERY_REQUIRED'
    case.notes['competing_reserve']={'pending_ack':409,'after_ack':422,'consent_without_reservation':409}
    assert verify_next().status_code==201
    case.notes['verification_before_local_close_before_ack_after_invalid_ack_after_ack']=[409,409,409,201]
    for identifier in (op['id'],op['fence_operation_id']):
        with pytest.raises(RuntimeError,match='PERMANENTLY_DISABLED'):deny_guard(sim.conn,'OPERATION',identifier)
    assert perform(sim,t)==packet
    with pytest.raises(RuntimeError,match='PERMANENTLY_DISABLED'):deny_guard(sim.conn,'SWAP',swap['id'])
    for command in read(case,'device_commands'):
        with pytest.raises(RuntimeError,match='PERMANENTLY_DISABLED'):sim.handle(jsonable_encoder(command))
    assert client.post('/v1/auth/logout',headers=headers(tech)).status_code==200
    assert close(keys[winner]).status_code==401
    verify_effects()
    old=next(p for p in read(case,'batteries') if p['id']==swap['old_battery_id'])
    assert old['holder_user_id']==swap['customer_id'] and old['compartment_id'] is None
    assert not any(p['holder_user_id'] for p in read(case,'batteries') if p['id']==swap['new_battery_id'])
    case.notes.update(terminal=current['state'],holds=3,refund_effects=1,return_effects=post,
                      concurrent=[r.status_code for r in results],terminal_ack=True)
