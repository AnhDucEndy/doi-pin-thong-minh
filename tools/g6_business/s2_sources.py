"""X06 full source binding, retaining exactly declared late pickup rejections."""
from datetime import datetime, timezone, timedelta
import json
import hashlib
from uuid import UUID
from psycopg import sql
from .adapter import require
from .s1_vertical import read


def verify(local, events, device, slots, bms, now, late, command=None, local_command=None):
    from app.domain.device import validate_event
    actual=[e for e in events if e['processing_error']!='SIMULATION_SEED_UNVERIFIED']
    byid={str(e['id']):e for e in actual}
    require(actual and len(byid)==len(actual) and len(local)==len({str(e['id']) for e in local})
            and set(byid)=={str(e['id']) for e in local},'S2_COMPLETE_SOURCE_IDS')
    require((not late and command is None and local_command is None) or
        (len(late)==3 and len(set(late))==3 and command is not None and local_command is not None),'S2_DECLARED_LATE_SET')
    command_id=str(command['id']) if command is not None else None
    if command is not None:
        require(command['kind']=='OPEN_SUPPLY' and command['state']=='UNKNOWN'
            and local_command['status']=='EXECUTED' and local_command['effects']==1
            and local_command['body']['id']==command_id
            and all(local_command['body'][k]==str(command[k]) for k in ('device_id','swap_id','compartment_id'))
            and local_command['body']['kind']==command['kind'] and local_command['body']['payload']==command['payload']
            and datetime.fromisoformat(local_command['body']['expires_at'].replace('Z','+00:00'))==command['expires_at']
            and local_command['hash']==hashlib.sha256(json.dumps({k:local_command['body'][k] for k in
                ('id','device_id','swap_id','compartment_id','kind','expires_at','payload')},sort_keys=True).encode()).hexdigest(),
            'S2_ACTUAL_LATE_COMMAND')
    require(set(late)<=set(byid),'S2_LATE_ROWS_PRESENT')
    sequences=set()
    for entry in local:
        body=entry['body'];observed,digest=validate_event(body);row=byid[str(entry['id'])]
        pair=(body['boot_id'],body['seq'])
        require(pair not in sequences,'S2_SOURCE_SEQ_UNIQUE');sequences.add(pair)
        require(body['event_id']==str(entry['id'])==str(row['id']) and str(row['device_id'])==str(device['id'])
            and str(row['boot_id'])==body['boot_id'] and row['seq']==body['seq'] and row['kind']==body['kind']
            and row['payload_hash']==digest and row['observed_at']==observed,'S2_SOURCE_BODY')
        require(entry['sent']==1 and row['processed_at'] is not None and observed<=row['received_at']<=now
                and row['processed_at']<=now,'S2_SOURCE_PROCESSED')
        receipt=entry['receipt']
        require(isinstance(receipt,dict) and receipt.get('event_id')==body['event_id'],'S2_LOCAL_RECEIPT')
        if str(row['id']) in late:
            require(row['accepted'] is False and row['processing_error']=='EVENT_STALE_OR_FUTURE'
                and receipt.get('processing_state')=='REJECTED' and body.get('command_id')==command_id
                and body['kind'] in ('DOOR','PRESENCE') and (now-observed).total_seconds()>15
                and row['received_at']>=command['created_at']+timedelta(seconds=60)
                and body['compartment_id']==str(command['compartment_id'])
                and body['swap_id']==str(command['swap_id']),'S2_EXACT_LATE_REJECTION')
        else:
            require(row['accepted'] is True and row['processing_error'] is None
                and receipt.get('processing_state')=='PROCESSED','S2_ACCEPTED_HISTORY')
        require(not (body['kind']=='COMMAND_ACK' and body['payload'].get('result')=='UNKNOWN'),'S2_UNKNOWN_ACK')
    boots={entry['body']['boot_id'] for entry in local}
    for boot in boots:
        seq=sorted(n for b,n in sequences if b==boot)
        require(seq==list(range(seq[-1]+1)),'S2_GAP_FREE_BOOT_HISTORY')
    late_rows=sorted((byid[i] for i in late),key=lambda r:r['seq'])
    if late_rows:
        require([r['kind'] for r in late_rows]==['DOOR','PRESENCE','DOOR']
            and [r['seq'] for r in late_rows]==list(range(late_rows[0]['seq'],late_rows[0]['seq']+3))
            and [r['payload']['door_state'] for r in late_rows]==['OPEN','OPEN','CLOSED']
            and [r['payload']['present'] for r in late_rows]==[True,False,False]
            and [r['payload']['observed_serial'] for r in late_rows]==[command['payload']['expected_serial'],None,None],
            'S2_EXACT_ORIGINAL_PICKUP_CHAIN')
    fresh=lambda t:t is not None and 0<=(now-t).total_seconds()<15
    require(device['enabled'] and fresh(device['last_received_at']),'S2_DEVICE_FRESH')
    current=[e for e in actual if e['boot_id']==device['boot_id'] and e['accepted']]
    snapshot=max((e for e in current if e['kind']=='SNAPSHOT'),key=lambda e:e['seq'])
    require(fresh(snapshot['observed_at']) and fresh(snapshot['received_at'])
            and device['last_seq']==max(e['seq'] for e in current),'S2_CURRENT_SNAPSHOT')
    projected=snapshot['payload']['slots']
    # Model/accepted snapshot agree; never manufacture BMS for a pin outside.
    require({s['compartment_id']:(s['door_state'],s['present'],s['observed_serial']) for s in slots}
        =={s['compartment_id']:(s['door_state'],s['present'],s['observed_serial']) for s in projected},'S2_MODEL_SNAPSHOT')
    present={s['battery_id'] for s in slots if s.get('battery_id')}
    require(present and {str(v['battery_id']) for v in bms}==present,'S2_PHYSICAL_BMS_SET')
    clocks=[device['last_received_at'],snapshot['observed_at'],snapshot['received_at']]
    for reading in bms:
        e=byid[str(reading['event_id'])]
        require(e['accepted'] and e['kind']=='TELEMETRY' and e['boot_id']==device['boot_id']
            and str(reading['battery_id'])==e['payload']['battery_id'] and reading['measured_at']==e['observed_at']
            and reading['received_at']==e['received_at'] and reading['quality_ok']
            and fresh(reading['measured_at']) and fresh(reading['received_at']),'S2_PRESENT_BMS_FRESH')
        clocks.extend([reading['measured_at'],reading['received_at']])
    return dict(passed=True,device_id=str(device['id']),boot_id=str(device['boot_id']),
        event_ids=sorted(byid),event_hashes={i:r['payload_hash'] for i,r in byid.items()},
        late_rejected_ids=late,present_battery_ids=sorted(present),current_snapshot_id=str(snapshot['id']),
        fresh_until=min(clocks)+timedelta(seconds=15),current_time=now,
        all_history_accounted=True,rejected_history_is_not_positive_proof=True)


def collect(policy, ledger):
    from app.seed import demo_id
    from psycopg.rows import dict_row
    from .native import database_parameters
    c=policy.config; data,_=database_parameters(c,policy.private['runtime_password'],'',dict(
        host='127.0.0.1',port=c.target[0],dbname=c.database,user=c.role,password=policy.private['runtime_password']))
    local=[dict(id=r[0],body=json.loads(r[1]),sent=r[2],receipt=json.loads(r[3]) if r[3] else None)
        for r in ledger.execute('SELECT id,body,sent,receipt FROM events ORDER BY rowid')]
    slots=[json.loads(r[0]) for r in ledger.execute('SELECT body FROM slots ORDER BY id')]
    present=[UUID(s['battery_id']) for s in slots if s.get('battery_id')]
    late_path=policy.output/'LATE_PICKUP_EVENTS.json'
    late=read(late_path) if late_path.exists() else dict(ids=[],command_id=None)
    command=None;local_command=None
    with policy.connect(**data) as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');db.row_factory=dict_row
        events=db.execute(sql.SQL('SELECT * FROM {}.device_events WHERE device_id=%s ORDER BY seq').format(sql.Identifier(c.schema)),(demo_id('device:S01'),)).fetchall()
        device=db.execute(sql.SQL('SELECT * FROM {}.devices WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id('device:S01'),)).fetchone()
        bms=db.execute(sql.SQL('SELECT DISTINCT ON (battery_id) * FROM {}.battery_telemetry WHERE battery_id=ANY(%s) ORDER BY battery_id,received_at DESC,id DESC').format(sql.Identifier(c.schema)),(present,)).fetchall()
        if late['ids']:
            command=db.execute(sql.SQL('SELECT * FROM {}.device_commands WHERE id=%s').format(sql.Identifier(c.schema)),(UUID(late['command_id']),)).fetchone()
            row=ledger.execute('SELECT status,effects,body,hash FROM commands WHERE id=?',(late['command_id'],)).fetchone()
            require(command is not None and row is not None,'S2_DECLARED_COMMAND_PRESENT')
            local_command=dict(status=row[0],effects=row[1],body=json.loads(row[2]),hash=row[3])
    return verify(local,events,device,slots,bms,datetime.now(timezone.utc),late['ids'],command,local_command)
