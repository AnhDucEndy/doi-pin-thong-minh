"""Five finite X05 orders. Runner-only hooks; no production predicate changes."""
from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID
import hashlib
import json
import re
import time

from .adapter import require, digest
from .s1_runner import Slice
from .s1_vertical import read, publish
from .s1_oracle import canonical, assert_zero_effects, assert_handover

SCENARIOS = {i: 'S1_X05_' + str(i) for i in range(6,11)}
UNCHANGED = ('batteries','payments','resource_reservations','device_commands')


def scoped_route(policy, method, path, body, actor):
    """Additional exact owned endpoints; never authorize provider dispatch."""
    from psycopg import sql
    from app.api import no_delivery_schemas as nd
    index=read(policy.output/'S1_EXECUTION_MANIFEST.json')['x05_index']
    swap = re.fullmatch(r'/v1/swaps/([a-f0-9-]{36})/recovery/(evidence|confirmations)', path)
    if swap:
        identity, suffix = swap.groups();policy.owned('swap_transactions',identity)
        if suffix=='evidence' and body.get('statement',{}).get('kind')=='BEGIN_OPERATION':return False
        require(method=='POST','X05_METHOD')
        selected=policy.query(sql.SQL('SELECT customer_id,station_id FROM {}.swap_transactions WHERE id=%s').format(sql.Identifier(policy.config.schema)),(UUID(identity),))
        require(len(selected)==1 and len(selected[0])==2,'X05_SWAP_PROJECTION')
        customer_id,station_id=selected[0]
        if suffix=='confirmations':
            nd.P8NDCustomerConfirmation.model_validate(body)
            require(actor[1]=='CUSTOMER' and str(customer_id)==actor[0],'X05_CUSTOMER')
            statement=body
        else:
            require(actor[1]=='TECHNICIAN','X05_TECHNICIAN');policy.assignment(actor[0],str(station_id))
            kind=body.get('statement',{}).get('kind')
            if kind=='TECHNICIAN_ATTEST':nd.P8NDTechnicianAttestation.model_validate(body)
            elif kind=='VERIFY_NO_DELIVERY_DECIDE':nd.P8NDDecideRequest.model_validate(body)
            else:
                from app.api.recovery_schemas import StructuredEvidence
                StructuredEvidence.model_validate(body)
                require(kind=='CLOSE_NO_EFFECT' and index in (6,7),'X05_CLOSURE_NEGATIVE_ONLY')
            statement=body['statement']
        op=policy.query(sql.SQL('SELECT swap_id,context_hash,protocol_version FROM {}.recovery_operations WHERE id=%s').format(sql.Identifier(policy.config.schema)),(UUID(statement['operation_id']),))
        require(len(op)==1 and str(op[0][0])==identity and op[0][1]==statement['context_hash'] and op[0][2]=='0.3','X05_OWNED_CONTEXT')
        return True
    payment=re.fullmatch(r'/v1/payments/([a-f0-9-]{36})/refund',path)
    if payment:
        from app.api.refunds import ReasonAction
        ReasonAction.model_validate(body);require(method=='POST' and actor[1]=='ADMIN' and index in (9,10),'X05_ADMIN')
        policy.owned('payments',payment[1])
        selected=policy.query(sql.SQL('SELECT swap_id FROM {}.payments WHERE id=%s').format(sql.Identifier(policy.config.schema)),(UUID(payment[1]),))
        require(len(selected)==1 and len(selected[0])==1,'X05_PAYMENT_PROJECTION')
        (swap_id,)=selected[0];policy.owned('swap_transactions',str(swap_id))
        return True
    return False


def install_hooks(output, kind, record, request_scope):
    """After actual station lock, before guards; callbacks attest real commit/rollback."""
    from app.application import assets, recovery, refunds
    from sqlalchemy import text, event, select
    from sqlalchemy.orm import Session
    original=assets.station_lock
    def station(session,db,station_id):
        result=original(session,db,station_id)
        rid=request_scope.get()
        if rid and session.info.get('x05_request')!=rid:
            facts=dict(event='x05_lock_acquired',request_id=rid,pid=__import__('os').getpid(),
                pg_pid=session.scalar(text('SELECT pg_backend_pid()')),
                transaction=session.scalar(text('SELECT txid_current()')),
                utc=str(session.scalar(text('SELECT clock_timestamp()'))))
            cases,swaps=db.table('recovery_cases'),db.table('swap_transactions')
            current=session.execute(select(cases.c.version,cases.c.operation_id).select_from(
                cases.join(swaps,cases.c.swap_id==swaps.c.id)).where(swaps.c.station_id==station_id)).first()
            facts.update(case_version=current[0] if current else None,operation_id=str(current[1]) if current and current[1] else None)
            session.info.update(x05_request=rid,x05_facts=facts);record(facts)
            arm=Path(output)/'X05_HOOK.json'
            if kind=='api0' and arm.exists():
                spec=read(arm);grant=read(Path(output)/'grants'/(rid+'.json'))
                require(spec['scenario']==SCENARIOS[read(Path(output)/'S1_EXECUTION_MANIFEST.json')['x05_index']],'X05_HOOK_SCOPE')
                if grant['body_hash']==spec['body_hash'] and not (Path(output)/'X05_BARRIER.json').exists():
                    publish(Path(output)/'X05_BARRIER.json',facts)
                    end=time.monotonic()+15
                    while not (Path(output)/'X05_RELEASE.json').exists():
                        require(time.monotonic()<end,'X05_BARRIER_TIMEOUT');time.sleep(.01)
        return result
    assets.station_lock=station
    for name in ('after_commit','after_rollback'):
        def ended(session,outcome=name):
            if request_scope.get() and session.info.get('x05_facts'):
                record({**session.info['x05_facts'],'event':'x05_transaction_end','outcome':outcome,
                        'utc':datetime.now(timezone.utc).isoformat()})
        event.listen(Session,name,ended)
    old_record=recovery.record
    def trace_record(session,*a,**kw):
        record(dict(event='request_transaction',request_id=request_scope.get(),pg_pid=session.scalar(text('SELECT pg_backend_pid()')),transaction=session.scalar(text('SELECT txid_current()'))))
        return old_record(session,*a,**kw)
    recovery.record=trace_record
    old_refund=refunds.protected_request
    def trace_refund(request,session,*a,**kw):
        record(dict(event='request_transaction',request_id=request_scope.get(),pg_pid=session.scalar(text('SELECT pg_backend_pid()')),transaction=session.scalar(text('SELECT txid_current()'))))
        return old_refund(request,session,*a,**kw)
    refunds.protected_request=trace_refund


def preserved(before, after, names=UNCHANGED):
    for name in names:require(canonical(before[name])==canonical(after[name]),'X05_PRESERVED_'+name)
    require(not after['recovery_cases'][0]['old_pin_settled'],'X05_OLD_OBLIGATION')
    require(len(after['resource_reservations'])==3 and all(v['released_at'] is None for v in after['resource_reservations']),'X05_HOLDS')
    assert_zero_effects(after)
    require(not any(v['state']=='SUCCEEDED' for v in after['refunds']),'X05_NO_PROVIDER_RESULT')


def successor_oracle(before, after, predecessor, successor):
    preserved(before,after)
    a,b=before['recovery_cases'][0],after['recovery_cases'][0]
    require(b['version']==a['version']+1 and str(b['operation_id'])==successor and b['new_pin_delivered']=='UNKNOWN','X05_SUCCESSOR_VERSION')
    require(len(after['recovery_operations'])==len(before['recovery_operations'])+1,'X05_ONE_SUCCESSOR')
    old=next(v for v in after['recovery_operations'] if str(v['id'])==predecessor)
    new=next(v for v in after['recovery_operations'] if str(v['id'])==successor)
    require(old['cancelled_at'] and old['consumed_at'] is None and str(new['supersedes_id'])==predecessor
        and new['context']['predecessor_context_hash']==old['context_hash'],'X05_CONTEXT_CHAIN')
    prior=next(v for v in before['recovery_operations'] if str(v['id'])==predecessor)
    require(canonical([{k:v for k,v in prior.items() if k!='cancelled_at'}])==canonical([{k:v for k,v in old.items() if k!='cancelled_at'}]),'X05_OLD_ROW_IMMUTABLE')
    require(new['base_case_version']==a['version'] and new['base_swap_version']==before['swap_transactions'][0]['version']
        and new['consumed_at'] is None and new['cancelled_at'] is None and new['context']['operation_id']==successor
        and (new['expires_at']-new['created_at']).total_seconds()==120
        and sum(v['consumed_at'] is None and v['cancelled_at'] is None for v in after['recovery_operations'])==1,'X05_CURRENT_CONTEXT_TTL')
    for name in ('swap_transactions','refund_eligibility_certificates','refund_certificate_redemptions','refund_certificate_revocations',
                 'refunds','refund_attempts','outbox_messages','recovery_attestations','devices',
                 'recovery_closure_intents','recovery_closure_receipts'):
        require(canonical(before[name])==canonical(after[name]),'X05_SUCCESSOR_PRESERVES_'+name)
    require(before['ledger']==after['ledger'] and before['charges']==after['charges'],'X05_NO_LOCAL_MUTATION')
    added=[v for v in after['audit_events'] if v['id'] not in {x['id'] for x in before['audit_events']}]
    require(len(added)==1 and added[0]['action']=='ND_SUCCESSOR_LINKED','X05_ONE_AUDIT')
    require(added[0]['before_data']['case']['version']==a['version'] and added[0]['after_data']['case']['version']==b['version'],'X05_AUDIT_VERSIONS')
    require(len(after['idempotency_records'])==len(before['idempotency_records'])+1,'X05_ONE_IDEMPOTENCY')


class X05Slice(Slice):
    remaining_x05=True
    def __init__(self,output,config):
        super().__init__(output,config)
        m=read(self.output/'S1_EXECUTION_MANIFEST.json');self.index=m['x05_index'];self.scenario=SCENARIOS[self.index]
        require(m['scenario']==self.scenario and read(self.output/'public.json')['x05_index']==self.index,'X05_SCENARIO')
        self.predecessor=None

    def facts(self,swap):
        result=super().facts(swap)
        for name in ('recovery_closure_intents','recovery_closure_receipts'):result[name]=self.rows(name)
        return result

    def remaining_setup(self):
        with self.source_boundary('x05-swap-charge'):self.create_swap_charge()
        self.wait(lambda:self.rows('swap_transactions',id=UUID(self.swap))[0]['state']=='REVIEW_REQUIRED','NACK review',35)
        require(self.rows('payments',swap_id=UUID(self.swap))[0]['state']=='SUCCEEDED','X05_CHARGE')
        require(len(self.rows('device_commands'))==1 and self.rows('device_commands')[0]['state']=='REJECTED','X05_TERMINAL_NACK')
        self.url='/v1/swaps/'+self.swap+'/recovery'
        publish(self.output/'setup_complete.json',dict(swap=self.swap,scenario=self.scenario,
            phase='LEGITIMATE_NACK_BEFORE_OPERATION',operation_created=False,physical_effects=0))

    def execute_reviewed(self,frozen):
        from .s1_execute import admit_fixture,source_hashes
        from .s1_review_envelope import ENVELOPE,stable_projection,revalidate_review
        self.setup()
        with self.source_boundary('x05-review') as proof:
            before=self.facts(self.swap);require(not before['alerts'],'X05_NO_ALERTS')
            actor=self.policy.actor(self.tokens['technician']['Authorization'])
            self.policy.assignment(actor[0],str(before['swap_transactions'][0]['station_id']))
            publish(self.output/'review_before.json',before);publish(self.output/'review_source.json',proof)
        admission=admit_fixture(self.output);publish(self.output/'setup_admission.json',admission)
        sha=lambda name:hashlib.sha256((self.output/name).read_bytes()).hexdigest()
        ready=dict(passed=True,source_hashes=frozen,scenario=self.scenario,fixture_runid=self.config.run_id,schema=self.config.schema,
            setup_complete_sha256=sha('setup_complete.json'),review_before_sha256=sha('review_before.json'),review_source_sha256=sha('review_source.json'),
            stable_projection_sha256=digest(stable_projection(before,proof)),dynamic_envelope=ENVELOPE,
            phase='BEFORE_OPERATION_AND_RECEIPT',execution_attempts=0)
        publish(self.output/'READY_FOR_FINAL_REVIEW.json',ready)
        end=time.monotonic()+180
        while not (self.output/'FINAL_REVIEW_APPROVAL.json').exists():
            require(time.monotonic()<end,'X05_FINAL_REVIEW_TIMEOUT');self.s.check_required();time.sleep(.05)
        gate=read(self.output/'FINAL_REVIEW_APPROVAL.json')
        require(gate['verdict']=='PASS' and gate['scenario']==self.scenario and gate['source_hashes']==frozen==source_hashes()
            and gate['fixture_runid']==self.config.run_id and gate['schema']==self.config.schema
            and gate['ready_sha256']==sha('READY_FOR_FINAL_REVIEW.json') and gate['admission_sha256']==sha('setup_admission.json')
            and gate['manifest_sha256']==sha('S1_EXECUTION_MANIFEST.json') and gate['dynamic_envelope']==ENVELOPE
            and gate['stable_projection_sha256']==ready['stable_projection_sha256'],'X05_FINAL_BINDING')
        with self.source_boundary('x05-pre-execution') as fresh:
            actual=self.facts(self.swap);validation=revalidate_review(before,actual,proof,fresh)
            require(self.policy.actor(self.tokens['technician']['Authorization'])==actor,'X05_ACTOR_CHANGED')
            self.policy.assignment(actor[0],str(actual['swap_transactions'][0]['station_id']))
            publish(self.output/'FINAL_DYNAMIC_REVALIDATION.json',validation)
        publish(self.output/'race_authorization_consumed.json',dict(scenario=self.scenario,one_execution=True,retries=0,source_hashes=frozen))
        return self.run_scenario()

    def prepare_operation(self):
        case=self.rows('recovery_cases')[0]
        body=dict(protocol_version='0.3',expected_version=case['version'],note='X05 legitimate predecessor',
            statement=dict(kind='BEGIN_OPERATION',purpose='VERIFY_NO_DELIVERY'))
        with self.source_boundary('x05-begin'):value,_=self.request('POST',self.url+'/evidence',body,self.tokens['technician'])
        self.context=value['operation'];self.predecessor=self.context['operation_id']
        if self.index==7:
            expiry=datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00'))
            self.wait(lambda:(expiry-datetime.now(timezone.utc)).total_seconds()<=12,'late first legitimate inspection',125)
        with self.source_boundary('x05-first-inspection'):
            publish(self.output/'inspections'/(self.predecessor+'.json'),dict(operation_id=self.predecessor))
        self.wait(lambda:(self.output/('receipt-published-'+self.predecessor+'.json')).exists(),'actual durable receipt',35)
        sim=self.rows('recovery_attestations',operation_id=UUID(self.predecessor),source_kind='SIMULATOR')[0]
        self.reference=dict(protocol_version='0.3',operation_id=self.predecessor,context_hash=self.context['context_hash'],
            stage='NO_DELIVERY_INSPECTION',receipt_id=str(sim['id']),receipt_hash=sim['payload_hash'])
        with self.source_boundary('x05-human-and-positive'):
            case=self.rows('recovery_cases')[0]
            tech=dict(protocol_version='0.3',expected_version=case['version'],note='X05 actual observation',
                statement=dict(**self.reference,kind='TECHNICIAN_ATTEST',actual_serial=sim['payload']['actual_serial'],observation='CONFIRM'))
            self.request('POST',self.url+'/evidence',tech,self.tokens['technician'])
            self.request('POST',self.url+'/confirmations',dict(**self.reference,confirm=True),self.tokens['customer'],expected=201)
            self.proof_before=self.facts(self.swap)
            now=datetime.now(timezone.utc)
            require(now<datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00')),'X05_PROOF_OPERATION_EXPIRED')
            proofs=self.rows('recovery_attestations',operation_id=UUID(self.predecessor))
            require(len(proofs)==3 and all(0<=(now-v[k]).total_seconds()<15 for v in proofs for k in ('observed_at','received_at')),'X05_POSITIVE_PROOFS_STALE')
            publish(self.output/'ACTUAL_THREE_SOURCE_REVALIDATION.json',dict(passed=True,at=now,operation=self.predecessor,
                references=self.reference,sessions={n:self.policy.actor(self.tokens[n]['Authorization']) for n in ('technician','customer')},
                ids=[v['id'] for v in proofs]))
            if self.index==7:
                # Freeze within the boundary already held, avoiding another simulator sleep cycle.
                publish(self.output/'pause_sim.json',{});publish(self.output/'pause_workers.json',{})
                for name in ('device_worker','payment_worker'):self.wait(lambda:(self.output/(name+'_paused.json')).exists(),'late proof worker boundary')
                self.early_frozen=self.facts(self.swap)
            if self.index in (8,9,10):
                value,self.decide_request=self.request('POST',self.url+'/evidence',self.decide_body(),self.tokens['technician'])
                self.decide_response=value
                require(value['certificate'] is not None,'X05_POSITIVE_CERTIFICATE')
                self.certificate_after=self.facts(self.swap);self.certificate=value['certificate']
                self.check_certificate(self.proof_before,self.certificate_after)
                publish(self.output/'certificate_after.json',self.certificate_after)
                if self.index==10:
                    before=self.certificate_after;payment=before['payments'][0]
                    self.redemption_response,self.redemption_request=self.request('POST','/v1/payments/'+str(payment['id'])+'/refund',dict(expected_version=payment['version'],reason='X05 verified no delivery'),self.tokens['admin'],expected=202)
                    self.redemption_after=self.facts(self.swap);self.check_redemption(before,self.redemption_after)
                    publish(self.output/'redemption_after.json',self.redemption_after)

    def decide_body(self):
        return dict(protocol_version='0.3',expected_version=self.rows('recovery_cases')[0]['version'],note='X05 decide exact observation',
            statement=dict(**self.reference,kind='VERIFY_NO_DELIVERY_DECIDE'))

    def freeze_sources(self,label):
        with self.source_boundary(label):
            publish(self.output/'pause_sim.json',{});publish(self.output/'pause_workers.json',{})
            for name in ('device_worker','payment_worker'):self.wait(lambda:(self.output/(name+'_paused.json')).exists(),'X05 worker boundary')
        self.wait(lambda:(self.output/'sim_paused.json').exists(),'X05 sim boundary')
        return self.facts(self.swap)

    def arm(self,body):
        from .s1_scope import body_hash
        publish(self.output/'X05_HOOK.json',dict(scenario=self.scenario,body_hash=body_hash(body)))

    def lock_observation(self,holder,minimum=1):
        import psycopg
        from psycopg.rows import dict_row
        from .s1_execute import authority
        _,admin=authority(self.config,self.output)
        def observe():
            with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=1500 -clock_timeout=500',row_factory=dict_row) as db:
                rows=db.execute('SELECT pid,backend_xid,wait_event_type,wait_event,pg_blocking_pids(pid) blockers FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))',(holder['pg_pid'],)).fetchall()
            return rows if len(rows)>=minimum else None
        rows=self.wait(observe,'X05 actual PG lock wait',2)
        require(all(v['wait_event_type']=='Lock' for v in rows),'X05_REAL_LOCK')
        return rows

    def run_scenario(self):
        self.prepare_operation();old_decide=self.decide_body()
        expiry=datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00'))
        closure=dict(expected_version=old_decide['expected_version'],note='X05 invalid cross-protocol closure',
            statement=dict(kind='CLOSE_NO_EFFECT',operation_id=self.predecessor,context_hash=self.context['context_hash']))
        if self.index!=7:self.wait(lambda:datetime.now(timezone.utc)>=expiry,'original natural expiry',125)
        if self.index==7:
            self.wait(lambda:(self.output/'sim_paused.json').exists(),'late proof sim boundary')
            before=self.early_frozen
            now=datetime.now(timezone.utc)
            require(now<expiry and all(0<=(now-v[k]).total_seconds()<15 for v in before['recovery_attestations'] for k in ('observed_at','received_at')),'X05_VALID_START_PROOFS')
            publish(self.output/'VALID_DECIDE_START.json',dict(passed=True,at=now,expires_at=expiry,
                operation_id=self.predecessor,proof_ids=[v['id'] for v in before['recovery_attestations']]))
        else:before=self.freeze_sources('x05-before-order')
        publish(self.output/'race_before.json',before)
        successor=dict(protocol_version='0.3',expected_version=before['recovery_cases'][0]['version'],note='X05 legitimate successor',
            statement=dict(kind='BEGIN_OPERATION',purpose='VERIFY_NO_DELIVERY',predecessor_id=self.predecessor))
        responses=[];locks=[]
        if self.index in (6,7,9):
            first=closure if self.index==6 else old_decide if self.index==7 else successor
            first_expected=(409,'QUIESCENCE_REQUIRED') if self.index==6 else (409,'RECOVERY_OPERATION_EXPIRED') if self.index==7 else 200
            self.arm(first)
            if self.index==7:
                import httpx
                self.clients[0].timeout=httpx.Timeout(15)  # transport wait only; original TTL unchanged
            with ThreadPoolExecutor(max_workers=3) as pool:
                f1=pool.submit(self.request,'POST',self.url+'/evidence',first,self.tokens['technician'],0,first_expected)
                holder=self.wait(lambda:read(self.output/'X05_BARRIER.json') if (self.output/'X05_BARRIER.json').exists() else None,'X05 held station',3)
                if self.index==7:
                    require(datetime.now(timezone.utc)<expiry,'X05_VALID_START_BEFORE_EXPIRY')
                    self.wait(lambda:(expiry-datetime.now(timezone.utc)).total_seconds()<=1,'near-expiry waiter',15)
                if self.index==9:
                    payment=before['payments'][0];secondpath='/v1/payments/'+str(payment['id'])+'/refund'
                    secondbody=dict(expected_version=payment['version'],reason='X05 old certificate after successor')
                    f2=pool.submit(self.request,'POST',secondpath,secondbody,self.tokens['admin'],1,(422,'REFUND_EVIDENCE_REQUIRED'))
                else:f2=pool.submit(self.request,'POST',self.url+'/evidence',successor,self.tokens['technician'],1,200)
                locks=self.lock_observation(holder)
                if self.index in (6,7):
                    third,third_expected=(old_decide,(409,'VERSION_CONFLICT')) if self.index==6 else (closure,(409,'QUIESCENCE_REQUIRED'))
                    f3=pool.submit(self.request,'POST',self.url+'/evidence',third,self.tokens['technician'],1,third_expected)
                    locks=self.lock_observation(holder,2)
                    if self.index==7:self.wait(lambda:datetime.now(timezone.utc)>=expiry,'natural expiry under station lock',3)
                publish(self.output/'locks.json',dict(holder=holder,waiters=locks));publish(self.output/'X05_RELEASE.json',{})
                v1,r1=f1.result(timeout=15);v2,r2=f2.result(timeout=6);responses=[r1,r2]
                winner=v1 if self.index==9 else v2
                if self.index in (6,7):_,r3=f3.result(timeout=6);responses.append(r3)
        else:
            # These positive decisions commit while valid; a successor only becomes legitimate later.
            winner,rid=self.request('POST',self.url+'/evidence',successor,self.tokens['technician'],1);responses=[rid]
        after=self.facts(self.swap);publish(self.output/'race_after.json',after)
        child=winner['operation']['operation_id'];successor_oracle(before,after,self.predecessor,child)
        self.check_failed_keys(before,after,responses,winner)
        self.check_transaction_order(responses,locks)
        publish(self.output/'race_result.json',dict(passed=True,scenario=self.scenario,requests=responses,
            case_before=before['recovery_cases'][0]['version'],case_after=after['recovery_cases'][0]['version'],
            successor=child,locks=locks,source_revalidation='ACTUAL_THREE_SOURCE_REVALIDATION.json'))
        self.finish_handover(after,child)
        return dict(scenario=self.scenario,passed=True,case_before=before['recovery_cases'][0]['version'],
            case_after=after['recovery_cases'][0]['version'],successor=child,physical_effects=0,provider_refund_effects=0,
            certificate_count=len(after['refund_eligibility_certificates']),refund_count=len(after['refunds']))

    def check_failed_keys(self,before,after,requests,winner):
        from .s1_scope import body_hash
        new=[v for v in after['idempotency_records'] if str(v['key']) not in {str(x['key']) for x in before['idempotency_records']}]
        require(len(new)==1 and new[0]['response_status']==200,'X05_ONLY_SUCCESSOR_CACHED')
        hashes={hashlib.sha256(str(v['key']).encode()).hexdigest() for v in new}
        matches=[rid for rid in requests if self.requests[rid]['key_hash'] in hashes]
        require(len(matches)==1,'X05_EXACT_SUCCESS_REQUEST')
        request=self.requests[matches[0]];row=new[0]
        require(row['request_hash']==request['body_hash'] and str(row['principal'])==request['actor'][0]
            and row['route']=='POST '+request['path'] and row['response_body_sha256']==body_hash(winner),'X05_EXACT_REQUEST_BODY')
        audit=next(v for v in after['audit_events'] if v['id'] not in {x['id'] for x in before['audit_events']})
        child=winner['operation']['operation_id'];case=before['recovery_cases'][0]
        require(str(audit['actor_id'])==request['actor'][0] and str(audit['correlation_id'])==str(case['swap_id'])
            and str(audit['before_data']['case']['operation_id'])==self.predecessor
            and str(audit['after_data']['case']['operation_id'])==child
            and audit['after_data']['references']['operation_id']==child,'X05_EXACT_AUDIT_CONTEXT')

    def check_transaction_order(self,requests,locks):
        events=[v for p in self.procs.values() for v in self.s.events(p)]
        traces={v['request_id']:v for v in events if v['event']=='request_transaction'}
        outcomes={rid:[v for v in events if v['event']=='x05_transaction_end' and v['request_id']==rid] for rid in requests}
        require(all(rid in traces and outcomes[rid] for rid in requests),'X05_ACTUAL_TRANSACTION_ENDS')
        if self.index in (6,7,9):
            holder=read(self.output/'X05_BARRIER.json')
            require(holder['request_id']==requests[0] and holder['pid']==self.procs['api0'].pid,'X05_HOLDER_LINK')
            require(traces[requests[1]]['pg_pid'] in {v['pid'] for v in locks}
                and traces[requests[1]]['pid']==self.procs['api1'].pid,'X05_WAITER_LINK')
            expected=['after_rollback','after_commit'] if self.index in (6,7) else ['after_commit','after_rollback']
            require(all(any(v['outcome']==kind for v in outcomes[rid]) for rid,kind in zip(requests,expected)),'X05_COMMIT_ROLLBACK_ORDER')
            if self.index in (6,7):
                require(traces[requests[2]]['pg_pid'] in {v['pid'] for v in locks}
                    and any(v['outcome']=='after_rollback' for v in outcomes[requests[2]]),'X05_CLOSURE_WAITER_ROLLBACK')
                second,third=traces[requests[1]]['pg_pid'],traces[requests[2]]['pg_pid']
                require(second!=third and second in next(v for v in locks if v['pid']==third)['blockers'],'X05_DISTINCT_ORDERED_WAITERS')
                acquired={v['request_id']:v for v in events if v['event']=='x05_lock_acquired'}
                require(acquired[requests[2]]['case_version']==acquired[requests[1]]['case_version']+1,'X05_SUCCESSOR_COMMITTED_BEFORE_REFUSAL')
        publish(self.output/'TRANSACTION_CORRELATION.json',dict(passed=True,traces={r:traces[r] for r in requests},outcomes=outcomes))

    def check_certificate(self,before,after):
        preserved(before,after)
        require(after['recovery_cases'][0]['version']==before['recovery_cases'][0]['version']+1
            and after['recovery_cases'][0]['new_pin_delivered']=='NO','X05_CERT_CASE')
        require(len(after['refund_eligibility_certificates'])==1 and not after['refunds'] and not after['refund_certificate_redemptions'],'X05_ONE_CERT')
        require(canonical(before['swap_transactions'])==canonical(after['swap_transactions'])
            and len(after['audit_events'])==len(before['audit_events'])+1 and len(after['idempotency_records'])==len(before['idempotency_records'])+1,'X05_CERT_ATOMIC')
        cert=after['refund_eligibility_certificates'][0]
        require(str(cert['operation_id'])==self.predecessor and cert['validated_at']<cert['valid_until']<=datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00')),'X05_CERT_BINDING')
        proofs={v['source_kind']:v for v in after['recovery_attestations']}
        require(str(cert['receipt_id'])==str(proofs['SIMULATOR']['id']) and str(cert['technician_attestation_id'])==str(proofs['TECHNICIAN']['id'])
            and str(cert['customer_attestation_id'])==str(proofs['CUSTOMER']['id'])
            and str(cert['issued_by'])==str(proofs['TECHNICIAN']['actor_user_id'])
            and str(cert['issuer_session_id'])==proofs['TECHNICIAN']['payload']['auth_session_id'],'X05_CERT_WITNESS_BINDING')
        event=next(v for v in after['audit_events'] if v['id'] not in {x['id'] for x in before['audit_events']})
        require(event['action']=='ND_CERTIFICATE_ISSUED' and str(event['after_data']['references']['certificate_id'])==str(cert['id'])
            and event['before_data']['case']['version']==before['recovery_cases'][0]['version']
            and event['after_data']['case']['version']==after['recovery_cases'][0]['version'],'X05_CERT_AUDIT')
        from app.domain.recovery import canonical_hash
        require(cert['payload_hash']==canonical_hash(cert['payload']) and cert['payload']['receipt_hash']==proofs['SIMULATOR']['payload_hash']
            and cert['payload']['case_version']==after['recovery_cases'][0]['version'],'X05_CERT_PAYLOAD')
        self.check_positive_idempotency(before,after,self.decide_request,self.decide_response,200)

    def check_redemption(self,before,after):
        preserved(before,after)
        require(after['swap_transactions'][0]['version']==before['swap_transactions'][0]['version']+1
            and after['swap_transactions'][0]['state']=='COMPENSATING','X05_REFUND_SWAP')
        require(canonical(before['recovery_cases'])==canonical(after['recovery_cases']) and canonical(before['recovery_operations'])==canonical(after['recovery_operations']),'X05_NO_OLD_SETTLEMENT')
        require(len(after['refunds'])==len(after['refund_attempts'])==len(after['refund_certificate_redemptions'])==1,'X05_SINGLE_INTENT')
        require(after['refunds'][0]['state']=='REQUESTED' and after['refund_attempts'][0]['generation']==0,'X05_INERT_ATTEMPT')
        jobs=[v for v in after['outbox_messages'] if v['kind']=='REFUND']
        require(len(jobs)==1 and jobs[0]['attempts']==0 and jobs[0]['delivered_at'] is None,'X05_INERT_OUTBOX')
        require(len(after['audit_events'])==len(before['audit_events'])+2 and len(after['idempotency_records'])==len(before['idempotency_records'])+1,'X05_REDEMPTION_ATOMIC')
        refund,attempt,redemption=after['refunds'][0],after['refund_attempts'][0],after['refund_certificate_redemptions'][0]
        payment=before['payments'][0];cert=before['refund_eligibility_certificates'][0];job=jobs[0]
        require(refund['payment_id']==payment['id'] and refund['amount_minor']==payment['amount_minor']
            and redemption['certificate_id']==cert['id'] and redemption['refund_id']==refund['id'] and redemption['payment_id']==payment['id']
            and attempt['refund_id']==refund['id'] and attempt['permit_id'] is None and job['aggregate_id']==refund['id'],'X05_REDEMPTION_LINKS')
        command=job['payload']['command']
        require(command['provider_key']==str(refund['provider_key']) and command['original_provider_reference']==payment['provider_reference']
            and command['payment_id']==str(payment['id']) and command['refund_id']==str(refund['id']) and command['attempt_id']==str(attempt['id'])
            and command['amount_minor']==payment['amount_minor'] and command['generation']==0 and command['currency']=='VND'
            and job['payload']['eligibility']['certificate_id']==str(cert['id']),'X05_INERT_COMMAND_BINDING')
        events=[v for v in after['audit_events'] if v['id'] not in {x['id'] for x in before['audit_events']}]
        require({v['action'] for v in events}=={'REFUND_REQUEST_CREATED','ND_CERTIFICATE_REDEEMED'},'X05_REDEMPTION_AUDITS')
        require(all(str(v['after_data']['references']['refund_id'] if v['action']=='ND_CERTIFICATE_REDEEMED' else v['aggregate_id'])==str(refund['id']) for v in events),'X05_REDEMPTION_AUDIT_REFERENCE')
        request=next(v for v in events if v['action']=='REFUND_REQUEST_CREATED')
        redeemed=next(v for v in events if v['action']=='ND_CERTIFICATE_REDEEMED')
        require(request['before_data']['refund'] is None and str(request['after_data']['refund']['id'])==str(refund['id'])
            and request['after_data']['refund']['charge_state']=='SUCCEEDED'
            and request['before_data']['recovery_snapshot']['case']['version']==before['recovery_cases'][0]['version']
            and request['after_data']['recovery_snapshot']['case']['version']==after['recovery_cases'][0]['version']
            and redeemed['before_data']['case']['version']==redeemed['after_data']['case']['version']==before['recovery_cases'][0]['version'],'X05_REDEMPTION_BEFORE_AFTER')
        require(all(str(v['after_data']['references']['certificate_id'])==str(cert['id']) for v in events),'X05_REDEEMED_CERT_REFERENCE')
        self.check_positive_idempotency(before,after,self.redemption_request,self.redemption_response,202)

    def check_positive_idempotency(self,before,after,rid,response,status):
        from .s1_scope import body_hash
        old={(str(v['principal']),v['route'],str(v['key'])) for v in before['idempotency_records']}
        added=[v for v in after['idempotency_records'] if (str(v['principal']),v['route'],str(v['key'])) not in old]
        require(len(added)==1,'X05_POSITIVE_IDEM_COUNT');row=added[0];request=self.requests[rid]
        cached_hash=row['response_body_sha256'];public_hash=body_hash(response)
        if status==202 and re.fullmatch(r'/v1/payments/[a-f0-9-]{36}/refund',request['path']):
            from .s1_responses import refund_public_projection
            require(row['response_projection_source_sha256']==cached_hash,'X05_RAW_CACHE_HASH_BINDING')
            cached_hash=row['response_public_body_sha256']
            public_hash=body_hash(refund_public_projection(response))
        require(str(row['principal'])==request['actor'][0] and row['route']=='POST '+request['path']
            and hashlib.sha256(str(row['key']).encode()).hexdigest()==request['key_hash']
            and row['request_hash']==request['body_hash'] and row['response_status']==status
            and cached_hash==public_hash,'X05_POSITIVE_IDEM_BINDING')

    def finish_handover(self,before,successor):
        publish(self.output/'inspections'/(successor+'.json'),dict(operation_id=successor))
        publish(self.output/'resume_sim.json',{})
        self.wait(lambda:(self.output/'handover_batch_queued.json').exists(),'fresh same-boot source batch')
        publish(self.output/'resume_workers.json',{});publish(self.output/'allow_handover_settle.json',{})
        self.wait(lambda:self.rows('recovery_attestations',operation_id=UUID(successor),source_kind='SIMULATOR'),'successor current receipt',35)
        publish(self.output/'pause_after_handover.json',{})
        self.wait(lambda:(self.output/'sim_handover_paused.json').exists(),'handover source boundary')
        self.wait(lambda:not [v for v in self.rows('device_events') if not v['processed_at'] and v['processing_error']!='SIMULATION_SEED_UNVERIFIED'],'handover projection drain')
        publish(self.output/'pause_workers_after.json',{})
        for name in ('device_worker','payment_worker'):self.wait(lambda:(self.output/(name+'_handover_paused.json')).exists(),'handover worker boundary')
        final=self.facts(self.swap);publish(self.output/'fence_handover_after.json',final)
        publish(self.output/'handover_assertions.json',assert_handover(before,final,self.predecessor,successor))
