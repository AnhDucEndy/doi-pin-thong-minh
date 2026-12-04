"""Read-only complete source eligibility, separate from transport completion."""
from datetime import datetime,timezone,timedelta
import json
from uuid import UUID

from psycopg import sql

from .adapter import require


def verify_history(local,events,device,bms,now,stale_seconds=15):
    """Use every actual event for this device, not a current-boot/swap suffix."""
    from app.domain.device import validate_event
    actual=[e for e in events if e['processing_error']!='SIMULATION_SEED_UNVERIFIED']
    require(bool(actual) and bool(local),'SOURCE_EMPTY')
    require(all(e['accepted'] and e['processed_at'] and e['processing_error'] is None for e in actual),'SOURCE_NOT_ACCEPTED_PROCESSED')
    ids=[str(e['id']) for e in actual];local_ids=[str(e['id']) for e in local]
    require(len(ids)==len(set(ids)) and len(local_ids)==len(set(local_ids)) and set(ids)==set(local_ids),'SOURCE_COMPLETE_IDENTITIES')
    byid={str(e['id']):e for e in actual};sequences=set()
    for entry in local:
        body=entry['body'];observed,digest=validate_event(body);row=byid[str(entry['id'])]
        receipt=entry['receipt'];pair=(body['boot_id'],body['seq'])
        require(pair not in sequences,'SOURCE_DUPLICATE_BOOT_SEQUENCE');sequences.add(pair)
        require(str(entry['id'])==body['event_id']==str(row['id']) and str(row['device_id'])==str(device['id'])
            and str(row['boot_id'])==body['boot_id'] and row['seq']==body['seq'] and row['kind']==body['kind']
            and row['payload_hash']==digest and row['observed_at']==observed,'SOURCE_BODY_BINDING')
        require(entry['sent']==1 and isinstance(receipt,dict) and receipt.get('event_id')==body['event_id']
            and receipt.get('processing_state')=='PROCESSED','SOURCE_LOCAL_DISPOSITION')
        require(observed<=row['received_at']<=now and row['processed_at']<=now,'SOURCE_CLOCK_LINEAGE')
        require(not (body['kind']=='COMMAND_ACK' and body['payload'].get('result')=='UNKNOWN'),'SOURCE_UNCERTAIN_COMMAND')
    fresh=lambda t:t is not None and 0<=(now-t).total_seconds()<stale_seconds
    require(device['enabled'] and fresh(device['last_received_at']),'SOURCE_CURRENT_DEVICE_FRESH')
    snapshots=[e for e in actual if e['kind']=='SNAPSHOT' and e['boot_id']==device['boot_id']]
    require(snapshots and fresh(max(snapshots,key=lambda e:e['observed_at'])['observed_at']),'SOURCE_CURRENT_SNAPSHOT')
    require(device['last_seq']==max(e['seq'] for e in actual if e['boot_id']==device['boot_id']),'SOURCE_CURRENT_SEQUENCE')
    require(len(bms)==5 and len({str(v['battery_id']) for v in bms})==5,'SOURCE_COMPLETE_BMS')
    for reading in bms:
        event=byid.get(str(reading['event_id']))
        require(event is not None and event['kind']=='TELEMETRY' and event['boot_id']==device['boot_id']
            and str(reading['battery_id'])==str(event['payload']['battery_id']) and reading['measured_at']==event['observed_at']
            and reading['received_at']==event['received_at'] and reading['quality_ok']
            and fresh(reading['measured_at']) and fresh(reading['received_at']),'SOURCE_CURRENT_BMS_FRESH')
    return dict(passed=True,actual_events=len(actual),ledger_events=len(local),seed_excluded=len(events)-len(actual),
        event_ids=ids,event_hashes={str(e['id']):e['payload_hash'] for e in actual},boot_id=str(device['boot_id']),last_seq=device['last_seq'],
        device_id=str(device['id']),station_id=str(device['station_id']),events=[{k:e[k] for k in ('id','boot_id','seq','kind','observed_at','received_at','payload_hash')} for e in actual],
        current_time=now,fresh_until=min([device['last_received_at'],max(snapshots,key=lambda e:e['observed_at'])['observed_at']]+[v[k] for v in bms for k in ('measured_at','received_at')])+timedelta(seconds=stale_seconds),
        BMS_event_ids=[str(v['event_id']) for v in bms],all_source_accepted_processed=True)


def collect(policy,ledger):
    """Actual dedicated runtime, readonly repeatable PG snapshot + held ledger."""
    from psycopg.rows import dict_row
    from .native import database_parameters
    from app.seed import demo_id
    from app.config import approved_policy
    c=policy.config
    params,_=database_parameters(c,policy.private['runtime_password'],'',dict(host='127.0.0.1',port=c.target[0],dbname=c.database,user=c.role,password=policy.private['runtime_password']))
    with policy.connect(**params) as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        require(db.execute('SHOW transaction_read_only').fetchone()==('on',),'SOURCE_READONLY')
        require(db.execute('SELECT session_user,current_user').fetchone()==(c.role,c.role),'SOURCE_RUNTIME_ROLE')
        db.row_factory=dict_row
        events=db.execute(sql.SQL('SELECT * FROM {}.device_events WHERE device_id=%s ORDER BY observed_at,id').format(sql.Identifier(c.schema)),(demo_id('device:S01'),)).fetchall()
        device=db.execute(sql.SQL('SELECT * FROM {}.devices WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id('device:S01'),)).fetchone()
        bms=db.execute(sql.SQL('SELECT DISTINCT ON (t.battery_id) t.* FROM {}.battery_telemetry t JOIN {}.batteries b ON b.id=t.battery_id JOIN {}.compartments s ON s.id=b.compartment_id WHERE s.station_id=%s ORDER BY t.battery_id,t.received_at DESC,t.id DESC').format(*[sql.Identifier(c.schema)]*3),(demo_id('S01'),)).fetchall()
    local=[dict(id=row[0],body=json.loads(row[1]),sent=row[2],receipt=json.loads(row[3]) if row[3] else None) for row in ledger.execute('SELECT id,body,sent,receipt FROM events ORDER BY rowid')]
    return verify_history(local,events,device,bms,datetime.now(timezone.utc),approved_policy()['telemetry_stale_seconds'])
