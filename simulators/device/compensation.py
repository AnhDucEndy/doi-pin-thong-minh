"""Explicit 8C operations. One SQLite commit contains the model effect and its receipt."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from app.api.compensation_schemas import Observation, TerminalAck
from app.domain.recovery import canonical_hash
from app.seed import demo_id
from simulators.device import no_delivery as nd
from simulators.device.recovery_fence import active


def require(ok):
    if not ok:
        raise ValueError('COMPENSATION_CONTEXT_MISMATCH')


def now():
    return datetime.now(timezone.utc)


def check_epoch(sim, ctx):
    fence = active(sim.conn)
    ledger = sim.conn.execute('SELECT ledger_id FROM recovery_local_identity').fetchone()[0]
    require(fence and fence['operation_id']==ctx['fence_operation_id']
            and fence['generation']==ctx['fence_generation'] and ledger==ctx['ledger_id']
            and fence['context_hash']==ctx['fence_context_hash'] and fence['boot_id']==sim.boot==ctx['boot_id'])
    nd.verify_history(sim.conn)
    require(not sim.conn.execute("SELECT 1 FROM commands WHERE status='UNKNOWN'").fetchone())
    require(not sim.conn.execute("SELECT 1 FROM recovery_action_ledger WHERE state='PREPARED'").fetchone())


def model(sim, ctx, inside):
    slots=sim.slots()
    ret=next(s for s in slots if s['compartment_id']==ctx['return_compartment_id'])
    supply=next(s for s in slots if s['compartment_id']==ctx['supply_compartment_id'])
    require(all(s['door_state']=='CLOSED' and not s['lock_released'] for s in (ret,supply)))
    require(supply['present'] and supply['observed_serial']==ctx['expected_serial']
            and supply['battery_id']==ctx['new_battery_id'])
    serial=ctx['old_serial']
    holder=sim.conn.execute('SELECT * FROM service_positions WHERE serial=?',(serial,)).fetchone()
    presenter=sim.conn.execute('SELECT * FROM service_presenters WHERE serial=?',(serial,)).fetchone()
    require(sum(s['observed_serial']==serial for s in slots)==int(inside))
    if inside:
        require(not holder and presenter and presenter['customer_id']==ctx['customer_id']
                and presenter['swap_id']==ctx['swap_id'] and ret['present']
                and ret['observed_serial']==serial and ret['battery_id']==ctx['old_battery_id'])
    else:
        require(holder and holder['customer_id']==ctx['customer_id'] and not presenter
                and not ret['present'] and ret['observed_serial'] is None and ret['battery_id'] is None)
    return ret,dict(presenter if inside else holder)


def hand_back(sim,ctx,task):
    conn=sim.conn
    ret,owner=model(sim,ctx,True)
    require(ctx['returning'] and task['effect_allowed'] is True and task['authorization_id']
            and now()<datetime.fromisoformat(task['valid_until']))
    empty=json.dumps(dict(ret,present=False,observed_serial=None,battery_id=None))
    args=(owner['serial'],owner['customer_id'])
    allowed={'slots':(ret['compartment_id'],empty),'service_presenters':args,'service_positions':args}
    conn.create_function('comp_return',3,lambda table,k,v:int(allowed.get(table)==(k,v)))
    try:
        conn.execute('UPDATE slots SET body=? WHERE id=?',(empty,ret['compartment_id']))
        conn.execute('DELETE FROM service_presenters WHERE serial=? AND customer_id=?',args)
        conn.execute('INSERT INTO service_positions VALUES (?,?)',args)
    finally:
        conn.create_function('comp_return',3,lambda *_:0)
    require(now()<datetime.fromisoformat(task['valid_until']))


def seal(conn,ctx):
    # The permanent swap denial also covers tasks en route during this transaction.
    for kind,identity in [('SWAP',ctx['swap_id']),('OPERATION',ctx['operation_id']),
                          ('OPERATION',ctx['fence_operation_id']),*conn.execute('SELECT kind,identity FROM nd_denials')]:
        if kind=='SERVICE':
            kind,identity='OPERATION',identity.split(':')[0]
        conn.execute('INSERT OR IGNORE INTO recovery_denied_effects VALUES (?,?,?)',
                     (kind,identity,ctx['operation_id']))
    require(conn.execute("SELECT 1 FROM recovery_denied_effects WHERE kind='SWAP' AND identity=?",
                         (ctx['swap_id'],)).fetchone())


def perform(sim,task,*,technician_token=None):
    ctx=task['context'];conn=sim.conn;kind=task['task_kind'];identity=ctx['operation_id']
    require(task['protocol_version']=='P8-COMP-0.1' and ctx['station_id']==str(demo_id(sim.code))
            and ctx['device_id']==str(demo_id('device:'+sim.code))
            and canonical_hash({k:v for k,v in ctx.items() if k!='context_hash'})==ctx['context_hash'])
    conn.execute('''CREATE TABLE IF NOT EXISTS compensation_receipts (
        operation_id TEXT, kind TEXT, task_hash TEXT, packet TEXT, PRIMARY KEY(operation_id,kind))''')
    conn.commit()
    def prior():
        row=conn.execute('SELECT * FROM compensation_receipts WHERE operation_id=? AND kind=?',
                         (identity,kind)).fetchone()
        if row:
            require(row['task_hash']==canonical_hash(task))
            return json.loads(row['packet'])
    cached=prior()
    if cached:return cached
    post=kind=='COMPENSATION_RETURN'
    if post:
        me=sim.http.get('/v1/me',headers={'Authorization':'Bearer '+technician_token})
        me.raise_for_status()
        require(me.json()['id']==ctx['created_by'] and me.json()['role']=='TECHNICIAN')
    response=sim.http.get('/v1/device/recovery-tasks')
    response.raise_for_status()
    require(task in response.json()['items'])
    if kind=='COMPENSATION_INSPECT':
        proof=nd.capture(sim,ctx,fence_operation_id=ctx['fence_operation_id'])
    conn.execute('BEGIN IMMEDIATE')
    try:
        cached=prior()
        if cached:
            conn.rollback()
            return cached
        check_epoch(sim,ctx)
        common=dict(protocol_version=task['protocol_version'],operation_id=identity,context_hash=ctx['context_hash'],
                    event_id=uuid4(),device_id=ctx['device_id'],boot_id=sim.boot,seq=nd.receipt_sequence(sim))
        if kind=='COMPENSATION_COMMITTED':
            terminal=task['terminal']
            last=conn.execute('SELECT packet FROM compensation_receipts WHERE operation_id=? AND kind=?',
                (identity,'COMPENSATION_RETURN' if ctx['returning'] else 'COMPENSATION_INSPECT')).fetchone()
            require(last and terminal['receipt_hash']==canonical_hash(json.loads(last[0]))
                    and terminal['context_hash']==ctx['context_hash'] and terminal['state']=='CLOSED_COMPENSATED'
                    and canonical_hash(terminal)==task['finalization_hash'])
            model(sim,ctx,False)
            seal(conn,ctx)
            conn.execute("UPDATE recovery_station_fence SET state='CLOSED' WHERE generation=?",(ctx['fence_generation'],))
            packet=TerminalAck(**common,action='TERMINAL_ACK',observed_at=now(),finalization_hash=task['finalization_hash'])
        else:
            require(now()<datetime.fromisoformat(ctx['expires_at']))
            if post:
                pre=conn.execute("SELECT packet FROM compensation_receipts WHERE operation_id=? AND kind='COMPENSATION_INSPECT'",
                                 (identity,)).fetchone()
                require(pre)
                proof=json.loads(pre[0])['no_delivery']
                hand_back(sim,ctx,task)
            inside=ctx['returning'] and not post
            ret,actual=model(sim,ctx,inside)
            if not inside:seal(conn,ctx)
            packet=Observation(**common,observed_at=now(),old_possession=dict(serial=actual['serial'],
                customer_id=actual['customer_id'],swap_id=ctx['swap_id'],never_accepted=not ctx['returning']),
                no_delivery=proof,terminal_sealed=not inside,effect_count_delta=int(post),
                authorization_id=task.get('authorization_id'),return_slot_empty=not ret['present'])
        value=packet.model_dump(mode='json')
        conn.execute('INSERT INTO compensation_receipts VALUES (?,?,?,?)',
                     (identity,kind,canonical_hash(task),json.dumps(value)))
        if post:
            require(now()<datetime.fromisoformat(task['valid_until']))
        conn.commit()
        sim.seq=max(sim.seq,packet.seq+1)
        return value
    except BaseException:
        conn.rollback()
        raise
