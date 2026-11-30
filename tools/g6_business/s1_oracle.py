"""Pure actual-snapshot assertions for ONE competing-successor scenario."""
import json
from .adapter import require


def canonical(rows):
    return sorted(json.dumps(r,sort_keys=True,default=str) for r in rows)


def assert_race(before,after,predecessor,winner,winning_request,losing_request):
    require(len(before['recovery_cases'])==len(after['recovery_cases'])==1,'ONE_CASE')
    a,b=before['recovery_cases'][0],after['recovery_cases'][0]
    require(type(a['version']) is int and b['version']==a['version']+1,'NUMERIC_CASE_VERSION')
    new_id=winner['operation']['operation_id']
    require(str(b['operation_id'])==new_id and winner['version']==b['version'],'CURRENT_SUCCESSOR')
    require(len(before['recovery_operations'])==1 and len(after['recovery_operations'])==2,'ONE_NEW_OPERATION')
    old=next(r for r in after['recovery_operations'] if str(r['id'])==predecessor)
    new=next(r for r in after['recovery_operations'] if str(r['id'])==new_id)
    require(old['cancelled_at'] is not None and old['consumed_at'] is None,'PREDECESSOR_CANCELLED_NOT_CONSUMED')
    require(str(new['supersedes_id'])==predecessor and new['context']['predecessor_id']==predecessor
        and new['context']['predecessor_context_hash']==old['context_hash'],'IMMUTABLE_PREDECESSOR_LINK')
    require(new['base_case_version']==a['version'] and new['base_swap_version']==before['swap_transactions'][0]['version'],'CONTEXT_BASE_VERSIONS')
    require(new['consumed_at'] is None and new['cancelled_at'] is None
        and sum(r['consumed_at'] is None and r['cancelled_at'] is None for r in after['recovery_operations'])==1,'ONE_VALID_CURRENT_SUCCESSOR')
    require((new['expires_at']-new['created_at']).total_seconds()==120 and new['context']['operation_id']==new_id,'IMMUTABLE_ORIGINAL_TTL')
    require(canonical([{k:v for k,v in r.items() if k!='cancelled_at'} for r in before['recovery_operations']])==canonical([{k:v for k,v in old.items() if k!='cancelled_at'}]),'ORIGINAL_CONTEXT_UNCHANGED')
    for name in ('swap_transactions','recovery_attestations','refund_eligibility_certificates','refund_certificate_redemptions',
                 'refund_certificate_revocations','refunds','refund_attempts','outbox_messages','batteries','payments','resource_reservations','devices'):
        require(canonical(before[name])==canonical(after[name]),'PRESERVED_'+name)
    require(before['ledger']==after['ledger'] and before['charges']==after['charges'],'NO_RACE_LEDGER_EFFECT')
    assert_zero_effects(before);assert_zero_effects(after)
    require(len(before['payments'])==1 and before['payments'][0]['state']=='SUCCEEDED' and len(before['resource_reservations'])==3,'PAYMENT_AND_THREE_HOLDS')
    require(not a['old_pin_settled'] and b['old_pin_settled']==a['old_pin_settled'],'OLD_OBLIGATION')
    require(all(len(after[n])==0 for n in ('refund_eligibility_certificates','refund_certificate_redemptions','refunds','refund_attempts')),'ZERO_FINANCIAL_CHILDREN')
    require(not any(x['kind']=='REFUND' for x in after['outbox_messages']),'ZERO_REFUND_DISPATCH')
    require(len(after['audit_events'])==len(before['audit_events'])+1,'ONE_RACE_AUDIT')
    before_ids={str(x['id']) for x in before['audit_events']}
    events=[x for x in after['audit_events'] if str(x['id']) not in before_ids]
    require(len(events)==1 and events[0]['action']=='ND_SUCCESSOR_LINKED','EXACT_AUDIT_ACTION')
    event=events[0]
    require(event['before_data']['case']['version']==a['version'] and event['after_data']['case']['version']==b['version'],'AUDIT_NUMERIC_VERSIONS')
    require(str(event['before_data']['case']['operation_id'])==predecessor and str(event['after_data']['case']['operation_id'])==new_id,'AUDIT_CURRENT_CHILD_LINK')
    require(new_id not in event['before_data']['operations'] and new_id in event['after_data']['operations']
        and event['after_data']['references']['operation_id']==new_id,'AUDIT_CHILD_CREATION_REFERENCES')
    require(str(event['actor_id'])==winning_request['actor'][0] and str(event['correlation_id'])==str(a['swap_id']),'AUDIT_ACTOR_CORRELATION')
    require(len(after['idempotency_records'])==len(before['idempotency_records'])+1,'ONE_SUCCESS_IDEMPOTENCY')
    import hashlib
    from .s1_scope import body_hash
    old_keys={(str(r['principal']),r['route'],str(r['key'])) for r in before['idempotency_records']}
    added=[r for r in after['idempotency_records'] if (str(r['principal']),r['route'],str(r['key'])) not in old_keys]
    require(len(added)==1,'EXACT_SUCCESS_IDEMPOTENCY_IDENTITY');idem=added[0]
    require(str(idem['principal'])==winning_request['actor'][0] and idem['route']=='POST '+winning_request['path']
        and hashlib.sha256(str(idem['key']).encode()).hexdigest()==winning_request['key_hash']
        and idem['request_hash']==winning_request['body_hash'] and idem['response_status']==200
        and idem['response_body_sha256']==body_hash(winner),'EXACT_WINNER_IDEMPOTENCY')
    require(not any(hashlib.sha256(str(r['key']).encode()).hexdigest()==losing_request['key_hash'] for r in after['idempotency_records']),'NO_LOSER_SUCCESS_IDEMPOTENCY')
    return dict(case_version_before=a['version'],case_version_after=b['version'],swap_version_before=before['swap_transactions'][0]['version'],
        swap_version_after=after['swap_transactions'][0]['version'],successor=new_id,predecessor=predecessor,operations_added=1,
        audit_added=1,idempotency_success_added=1,certificates=0,refunds=0,setup_mock_charges=1,provider_effects=0,physical_effects=0)


def ledger_rows(facts,table):
    return [dict(zip(facts['ledger_columns'][table],row)) for row in facts['ledger'][table]]


def assert_zero_effects(facts):
    require(all(r['effects']==0 for r in ledger_rows(facts,'commands')),'ZERO_COMMAND_EFFECTS')
    require(all(r['effects']==0 for r in ledger_rows(facts,'service_operations')),'ZERO_SERVICE_EFFECTS')
    require(not facts['ledger']['recovery_action_ledger'],'NO_PHYSICAL_ACTION_LEDGER')
    require(len(facts['charges'])==1 and facts['charges'][0][7]=='SUCCEEDED','ONE_REAL_SETUP_MOCK_CHARGE')


def assert_handover(before,after,predecessor,successor):
    old=ledger_rows(before,'recovery_station_fence');new=ledger_rows(after,'recovery_station_fence')
    require(len(old)==1 and old[0]['state']=='ACTIVE' and old[0]['operation_id']==predecessor,'ORIGINAL_ACTIVE_FENCE')
    require(len(new)==2 and sum(r['state']=='ACTIVE' for r in new)==1,'ONE_ACTIVE_SUCCESSOR_FENCE')
    previous=next(r for r in new if r['operation_id']==predecessor);current=next(r for r in new if r['operation_id']==successor)
    require(previous['state']=='CLOSED' and current['state']=='ACTIVE' and current['generation']>previous['generation'],'ATOMIC_FENCE_OWNERSHIP')
    require(previous['boot_id']==current['boot_id']==old[0]['boot_id'],'ACTUAL_BOOT_LINEAGE')
    require(set(tuple(r) for r in before['ledger']['nd_denials'])<=set(tuple(r) for r in after['ledger']['nd_denials']),'PERMANENT_DENIAL_UNION')
    require(before['ledger']['recovery_local_identity']==after['ledger']['recovery_local_identity'],'SAME_LEDGER_IDENTITY')
    prior_receipts=ledger_rows(before,'nd_receipts');receipts=ledger_rows(after,'nd_receipts')
    require(len(prior_receipts)==1 and len(receipts)==2,'TWO_ACTUAL_RECEIPTS')
    require(next(r for r in receipts if r['operation_id']==predecessor)['packet']==prior_receipts[0]['packet'],'IMMUTABLE_ORIGINAL_RECEIPT')
    require(after['ledger']['nd_journal'][:len(before['ledger']['nd_journal'])]==before['ledger']['nd_journal'],'JOURNAL_PREFIX_PRESERVED')
    require(after['recovery_cases'][0]['version']==before['recovery_cases'][0]['version']+1,'INSPECTION_VERSION_SEPARATE')
    for name in ('swap_transactions','batteries','payments','resource_reservations','refunds','refund_attempts','refund_certificate_redemptions','refund_eligibility_certificates','outbox_messages'):
        require(canonical(before[name])==canonical(after[name]),'HANDOVER_PRESERVED_'+name)
    assert_zero_effects(after)
    return dict(passed=True,active_successor=successor,old_closed=predecessor,old_generation=previous['generation'],new_generation=current['generation'],boot=current['boot_id'],denials_preserved=len(before['ledger']['nd_denials']),receipts=2,physical_effects=0)
