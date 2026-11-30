"""The exact permitted same-boot telemetry renewal during independent review."""
import json
from .adapter import require,digest

ENVELOPE='S1_OFFICIAL_SAME_BOOT_TELEMETRY_ONLY_V1'


def normalized(value):return json.loads(json.dumps(value,default=str))


def stable_projection(facts,proof):
    facts=normalized(facts);device=proof['device_id'];station=proof['station_id']
    facts['devices']=[{k:v for k,v in r.items() if k not in ('last_seq','last_received_at','version')} if r['id']==device else r for r in facts['devices']]
    facts['compartments']=[{k:v for k,v in r.items() if k not in ('observed_at','version')} if r['station_id']==station else r for r in facts['compartments']]
    facts.pop('audit_events');facts['ledger'].pop('nd_journal')
    return facts


def revalidate_review(before,after,oldproof,newproof):
    b,a,old,new=map(normalized,(before,after,oldproof,newproof))
    require(old['device_id']==new['device_id'] and old['boot_id']==new['boot_id'],'REVIEW_SAME_DEVICE_BOOT')
    require(stable_projection(b,old)==stable_projection(a,new),'REVIEW_DOMAIN_STATE_CHANGED')
    require(all(new['event_hashes'].get(k)==v for k,v in old['event_hashes'].items()),'REVIEW_SOURCE_PREFIX_CHANGED')
    oldids=set(old['event_ids']);extra=[e for e in new['events'] if e['id'] not in oldids]
    require(new['events'][:len(old['events'])]==old['events'],'REVIEW_EVENT_ORDER_PREFIX')
    require(all(e['kind'] in ('SNAPSHOT','HEARTBEAT','TELEMETRY') and e['boot_id']==old['boot_id'] and e['seq']>old['last_seq'] for e in extra),'REVIEW_UNAPPROVED_SOURCE_SUFFIX')
    oldaudit={r['id']:r for r in b['audit_events']};newaudit={r['id']:r for r in a['audit_events']}
    require(all(newaudit.get(k)==v for k,v in oldaudit.items()),'REVIEW_AUDIT_PREFIX')
    added=[r for k,r in newaudit.items() if k not in oldaudit]
    require(len(added)==len(extra) and {r['aggregate_id'] for r in added}=={e['id'] for e in extra}
        and all(r['action']=='DEVICE_EVENT_PROCESSED' and r['after_data']['accepted'] is True and r['after_data']['error'] is None for r in added),'REVIEW_ONLY_SOURCE_PROCESSING_AUDIT')
    require(a['ledger']['nd_journal'][:len(b['ledger']['nd_journal'])]==b['ledger']['nd_journal'],'REVIEW_JOURNAL_PREFIX')
    journal=a['ledger']['nd_journal'][len(b['ledger']['nd_journal']):]
    require(all(row[1]=='events' for row in journal),'REVIEW_ONLY_SOURCE_JOURNAL')
    olddevices={r['id']:r for r in b['devices']};newdevices={r['id']:r for r in a['devices']}
    require(newdevices[old['device_id']]['version']==olddevices[old['device_id']]['version']+len(extra),'REVIEW_DEVICE_VERSION_LINEAGE')
    contacts=[e for e in extra if e['kind'] in ('SNAPSHOT','HEARTBEAT')]
    require(newdevices[old['device_id']]['last_received_at']==(contacts[-1]['received_at'] if contacts else olddevices[old['device_id']]['last_received_at']),'REVIEW_CONTACT_TIMESTAMP_LINEAGE')
    snapshots=[e for e in extra if e['kind']=='SNAPSHOT']
    oldslots={r['id']:r for r in b['compartments']}
    for row in a['compartments']:
        prior=oldslots[row['id']]
        require(row['version']==prior['version']+(len(snapshots) if row['station_id']==old['station_id'] else 0),'REVIEW_SLOT_VERSION_LINEAGE')
        if row['station_id']==old['station_id'] and snapshots:require(row['observed_at']==snapshots[-1]['received_at'],'REVIEW_SLOT_TIMESTAMP_LINEAGE')
    return dict(passed=True,envelope=ENVELOPE,stable_projection_sha256=digest(stable_projection(a,new)),renewal_events=len(extra),renewal_audit=len(added),same_boot=new['boot_id'])
