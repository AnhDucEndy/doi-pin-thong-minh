"""Executable controller for exactly one competing-successor vertical slice.

Setup and race are separate commands. Race requires independent review evidence.
No provisioning on import; no legacy main/environment/launch is invoked.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from uuid import UUID,uuid4

from .adapter import require
from .integration import IntegrationSupervisor
from .s1_scope import child_environment
from .s1_vertical import ROOT,Policy,read,publish,ledger_root


def wait(fn,label,seconds=20,check=lambda:None):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        check()
        result=fn()
        check()
        if result:return result
        time.sleep(.04)
    raise RuntimeError('S1_WAIT_TIMEOUT:'+label)


def classify_boot_batch(events,batch,historical):
    current_ids={str(v['id']) for v in events}
    require(len(events)==7 and len(current_ids)==7 and sorted(v['seq'] for v in events)==list(range(7))
        and sum(v['kind']=='TELEMETRY' for v in events)==5
        and current_ids.isdisjoint(historical) and current_ids|set(historical)==set(batch['event_ids'])
        and len(batch['event_ids'])==7+len(historical) and len(historical) in (0,7),'COMPLETE_BOOT_BATCH')
    return current_ids


class Processes(IntegrationSupervisor):
    def __init__(self,*a,**kw):
        import threading
        self.record_lock=threading.RLock()
        super().__init__(*a,**kw)
        self.stopping=set();self.failure=None;self.journal_failure=None;self.abort_errors=[];self.abort_records=[]
        self.monitor_stop=threading.Event();self.abort_lock=threading.RLock()
        self.monitor=threading.Thread(target=self._monitor,name='s1-owned-liveness',daemon=True);self.monitor.start()

    def _monitor(self):
        while not self.monitor_stop.wait(.025):
            try:self.check_required()
            except Exception as error:
                if not self.failure and not self.journal_failure:
                    self.failure=dict(pid=os.getpid(),kind='monitor',exit_code=None,error_type=type(error).__name__)
                    self.safe_record(dict(event='liveness_monitor_failure',**self.failure))
                # Even a failed failure-record must not disable owned abort.
                self.terminate_remaining()
                return

    def check_required(self):
        if self.journal_failure:
            self.terminate_remaining();require(False,'S1_JOURNAL_FAILED')
        with self.record_lock:
            if self.failure:require(False,'S1_REQUIRED_CHILD_EXIT')
            for pid,p in list(self.owned.items()):
                if pid in self.exits or pid in self.stopping or self.kinds.get(pid)=='write_probe':continue
                code=p.poll()
                if code is not None:
                    self.failure=dict(pid=pid,kind=self.kinds[pid],exit_code=code,detected_monotonic=time.monotonic())
                    self.safe_record(dict(event='unexpected_required_exit',**self.failure));break
        if self.failure:
            self.terminate_remaining();require(False,'S1_REQUIRED_CHILD_EXIT')

    def terminate_remaining(self):
        # Signal ALL live owned children first, then wait; workers do not keep
        # ticking while earlier API waits consume an abort timeout.
        with self.abort_lock:
            self.monitor_stop.set();deadline=time.monotonic()+5
            with self.record_lock:pending=[(pid,p) for pid,p in self.owned.items() if pid not in self.exits];self.stopping.update(pid for pid,_ in pending)
            for pid,p in pending:
                if p.poll() is None:
                    self.safe_record(dict(event='owned_failure_termination',pid=pid,kind=self.kinds[pid]))
                    try:p.terminate()
                    except Exception as error:
                        from .s1_failure import exception_info
                        self.abort_errors.append(dict(phase='terminate',pid=pid,error=exception_info(error)))
            for pid,p in pending:
                try:code=p.wait(timeout=max(.01,deadline-time.monotonic()))
                except Exception as error:
                    from .s1_failure import exception_info
                    self.abort_errors.append(dict(phase='wait',pid=pid,error=exception_info(error)))
                    self.safe_record(dict(event='owned_abort_deadline',pid=pid));continue
                with self.record_lock:
                    self.exits.add(pid)
                    for stream in self.logs[pid]:
                        try:stream.close()
                        except Exception as error:
                            from .s1_failure import exception_info
                            self.abort_errors.append(dict(phase='stream_close',pid=pid,error=exception_info(error)))
                    self.safe_record(dict(event='failure_wait',pid=pid,kind=self.kinds[pid],exit_code=code))

    def stop_monitor(self):
        self.monitor_stop.set()
        if __import__('threading').current_thread() is not self.monitor:self.monitor.join(timeout=1)
        require(not self.monitor.is_alive(),'S1_MONITOR_JOIN')

    def record(self,value):
        with self.record_lock:
            require(self.journal_failure is None,'S1_JOURNAL_FAILED')
            try:super().record(value)
            except Exception as error:
                from .s1_failure import exception_info
                self.journal_failure=exception_info(error);raise

    def safe_record(self,value):
        """Abort logging may fail; signaling/waiting owned handles never depends on it."""
        with self.record_lock:
            self.abort_records.append(dict(value))
            try:super().record(value)
            except Exception as error:
                from .s1_failure import exception_info
                info=exception_info(error)
                if self.journal_failure is None:self.journal_failure=info
                self.abort_errors.append(dict(phase='abort_journal',error=info))

    def stop_integration(self,p):
        self.check_required()
        require(self.owned.get(p.pid) is p and p.poll() is None,'NOT_OWNED_RUNNING')
        events=self.events(p);require(events[0]['pid']==p.pid and events[0]['parent_pid']==os.getpid(),'OWNED_STOP_IDENTITY')
        with self.record_lock:self.stopping.add(p.pid)
        publish(self.integration_output/('child-'+self.kinds[p.pid])/'stop.json',dict(pid=p.pid))
        self.record(dict(event='graceful_stop',pid=p.pid));return self.wait_integration(p)
    def launch_integration(self,kind):
        self.check_required()
        require(kind in ('api0','api1','mock','device_worker','payment_worker','sim','write_probe') and kind not in self.kinds.values(),'S1_ENTRYPOINT')
        private=read(self.integration_output/'private_s1.json')
        env=child_environment(self.config,private['runtime_password'],os.environ)
        script=self.root/'tools/g6_business/s1_vertical.py'
        stdout=(self.output/(kind+'.stdout.log')).open('xb');stderr=(self.output/(kind+'.stderr.log')).open('xb')
        command=[sys._base_executable,'-I','-B',str(script),str(self.integration_output),kind]
        p=subprocess.Popen(command,cwd=self.output,env=env,stdout=stdout,stderr=stderr,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        with self.record_lock:self.owned[p.pid]=p;self.kinds[p.pid]=kind;self.logs[p.pid]=(stdout,stderr)
        import hashlib
        self.record(dict(event='s1_start',pid=p.pid,parent_pid=os.getpid(),kind=kind,command=command,
                         source_hash=hashlib.sha256(script.read_bytes()).hexdigest(),environment_keys=sorted(env)))
        return p

    def ready(self,p,timeout=20):
        def check():
            require(p.poll() is None,'S1_CHILD_DIED')
            events=self.events(p)
            return next((e for e in events if e['event']=='ready'),None)
        event=wait(check,'child readiness',timeout,check=self.check_required)
        require(event['pid']==p.pid and event['parent_pid']==os.getpid(),'S1_ACTUAL_PROCESS')
        self.record(dict(event='s1_ready',kind=self.kinds[p.pid],identity=event))


class Slice:
    def __init__(self,output,config):
        self.output=Path(output);self.config=config;self.private=read(self.output/'private_s1.json')
        self.ledgers=ledger_root(self.output,config)
        self.requests={}
        self.s=Processes(ROOT,self.output,config);self.procs={}
        self.policy=Policy(self.output,config,self.private,self.s.record)
        import httpx
        self.clients=[httpx.Client(base_url='http://127.0.0.1:'+str(p),trust_env=False,follow_redirects=False,timeout=6) for p in config.ports[:2]]

    def wait(self,fn,label,seconds=20):return wait(fn,label,seconds,check=self.s.check_required)

    def launch(self,kind):
        p=self.s.launch_integration(kind);self.procs[kind]=p
        if kind=='write_probe':self.s.wait_integration(p)
        else:self.s.ready(p)
        return p

    def source_boundary(self,label):
        from contextlib import contextmanager
        @contextmanager
        def held():
            self.source_gate_seq=getattr(self,'source_gate_seq',0)+1
            name='source-pause-'+str(self.source_gate_seq).zfill(3)
            publish(self.output/(name+'.json'),dict(label=label))
            self.wait(lambda:(self.output/(name+'-ack.json')).exists(),'source cycle boundary')
            self.wait(lambda:not [v for v in self.rows('device_events') if not v['processed_at'] and v['processing_error']!='SIMULATION_SEED_UNVERIFIED'],'source drain')
            start=time.monotonic()
            import sqlite3
            with sqlite3.connect((self.ledgers/'S01.sqlite3').as_uri()+'?mode=ro',uri=True) as ledger:
                proof=self.policy.eligible(ledger)
            publish(self.output/('source-eligible-'+label+'.json'),proof)
            yield proof
            self.s.check_required();require(time.monotonic()-start<8,'SOURCE_BOUNDARY_DEADLINE')
            publish(self.output/(name+'-resume.json'),{})
        return held()

    def request(self,method,path,body=None,headers=None,api=0,expected=200):
        require(not getattr(self,'dispatch_stopped',False),'S1_DISPATCH_STOPPED')
        self.s.check_required()
        body=body or {};headers=dict(headers or {})
        if method=='POST':headers.setdefault('Idempotency-Key',str(uuid4()))
        rid=self.policy.grant(method,path,body,headers);headers['X-S1-Request-ID']=rid
        packet=read(self.output/'grants'/(rid+'.json'))
        self.requests[rid]=dict(request_id=rid,method=method,path=path,body_hash=packet['body_hash'],key_hash=packet['idem_hash'],actor=packet['actor'])
        self.s.check_required()
        if hasattr(self,'race_fresh_until') and body.get('statement',{}).get('predecessor_id')==getattr(self,'predecessor',None):
            require(datetime.now(timezone.utc)<self.race_fresh_until,'RACE_DISPATCH_FRESHNESS')
        self.s.record(dict(event='controller_dispatch',request_id=rid,api=api,method=method,path=path,
            utc=datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')))
        response=self.clients[api].request(method,path,json=body if method=='POST' else None,headers=headers)
        value=response.json()
        from .s1_responses import refund_response_capture
        captured=refund_response_capture(method,path,response.status_code,value)
        if captured is not None:publish(self.output/('refund-public-response-'+rid+'.json'),captured)
        from .s1_scope import body_hash
        self.s.record(dict(event='controller_response',request_id=rid,api=api,method=method,path=path,
            body_hash=body_hash(body),key_hash=__import__('hashlib').sha256(headers.get('Idempotency-Key','').encode()).hexdigest(),
            status=response.status_code,error_code=value.get('code') if isinstance(value,dict) else None))
        from .s1_responses import validate_response
        validate_response(method,path,response.status_code,value,expected,body)
        return value,rid

    def rows(self,table,**filters):
        from psycopg import sql
        q=sql.SQL('SELECT * FROM {}.{}').format(sql.Identifier(self.config.schema),sql.Identifier(table))
        if filters:q+=sql.SQL(' WHERE ')+sql.SQL(' AND ').join(sql.SQL('{}=%s').format(sql.Identifier(k)) for k in filters)
        with self.policy.connect(**self.dbparams()) as c:
            from psycopg.rows import dict_row
            c.row_factory=dict_row
            return c.execute(q,tuple(filters.values())).fetchall()

    def dbparams(self):
        from .native import database_parameters
        return database_parameters(self.config,self.private['runtime_password'],'',dict(host='127.0.0.1',port=self.config.target[0],dbname=self.config.database,user=self.config.role,password=self.private['runtime_password']))[0]

    def facts(self,swap):
        names=['recovery_cases','swap_transactions','recovery_operations','recovery_attestations','refund_eligibility_certificates',
               'refund_certificate_redemptions','refund_certificate_revocations','refunds','refund_attempts','outbox_messages',
               'audit_events','idempotency_records','batteries','payments','resource_reservations','devices',
               'compartments','alerts','device_commands','recovery_inspection_inbox']
        data={n:self.rows(n) for n in names}
        # Do not export QR/login credentials from cached successful responses.
        from .s1_scope import body_hash
        for row in data['idempotency_records']:
            row['response_body_sha256']=body_hash(row['response_body'])
            if row['response_status']==202 and __import__('re').fullmatch(r'POST /v1/payments/[a-f0-9-]{36}/refund',row['route']):
                from .s1_responses import refund_public_projection
                row['response_public_body_sha256']=body_hash(refund_public_projection(row['response_body']))
                row['response_projection_source_sha256']=row['response_body_sha256']
            row['response_body']={'redacted':True}
        import sqlite3
        path=self.ledgers/'S01.sqlite3'
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as c:
            names=('commands','recovery_station_fence','nd_denials','nd_receipts','slots','service_operations','service_positions','recovery_action_ledger','nd_journal','recovery_local_identity')
            data['ledger']={name:c.execute('SELECT * FROM "'+name+'" ORDER BY 1').fetchall() for name in names}
            data['ledger_columns']={name:[row[1] for row in c.execute('PRAGMA table_info("'+name+'")')] for name in names}
        with sqlite3.connect((self.ledgers/'payment.sqlite3').as_uri()+'?mode=ro',uri=True) as c:
            data['charges']=c.execute('SELECT * FROM charges').fetchall()
        return data

    def setup(self):
        from app.seed import demo_id
        self.launch('api0');self.launch('api1');self.launch('mock');self.launch('write_probe')
        tokens={}
        for name in ('technician','customer','admin'):
            value,_=self.request('POST','/v1/auth/login',dict(username=name,password=self.private['passwords'][name]))
            tokens[name]={'Authorization':'Bearer '+value['access_token']}
        self.tokens=tokens
        if read(self.output/'public.json').get('fresh_s1'):
            self.launch('sim')
            batch=self.wait(lambda:read(self.output/'first_batch_queued.json') if (self.output/'first_batch_queued.json').exists() else None,'fresh full batch')
            events=self.rows('device_events',device_id=demo_id('device:S01'),boot_id=UUID(batch['boot_id']))
            classify_boot_batch(events,batch,[])
            self.launch('device_worker');publish(self.output/'allow_first_settle.json',{})
            self.launch('payment_worker')
        else:self.launch('device_worker');self.launch('payment_worker');self.launch('sim')
        def snapshot():
            rows=[v for v in self.rows('device_events',device_id=demo_id('device:S01'),kind='SNAPSHOT') if v['accepted'] and v['processed_at']]
            return max(rows,key=lambda v:v['observed_at']) if rows else None
        snap=self.wait(snapshot,'processed physical snapshot')
        self.wait(lambda:any(v['quality_ok'] and v['measured_at']>=snap['observed_at'] for v in self.rows('battery_telemetry',battery_id=demo_id('S01:battery:2'))),'processed physical BMS')
        pin=self.rows('batteries',id=demo_id('S01:battery:2'))[0]
        self.request('POST','/v1/batteries/'+str(pin['id'])+'/actions',dict(expected_version=pin['version'],action='ACTIVATE',reason='actual simulator setup',evidence_event_id=str(snapshot()['id'])),tokens['technician'])
        for n in (1,2):
            slot=self.rows('compartments',id=demo_id('S01:slot:'+str(n)))[0]
            self.request('POST','/v1/compartments/'+str(slot['id'])+'/actions',dict(expected_version=slot['version'],action='RESTORE',reason='actual snapshot setup',evidence_event_id=str(snapshot()['id'])),tokens['technician'])
        self.remaining_setup()

    def create_swap_charge(self):
        from app.seed import demo_id
        tokens=self.tokens
        qr,_=self.request('POST','/v1/qr-challenges',dict(station_id=str(demo_id('S01'))),tokens['customer'],expected=201)
        challenge=self.rows('qr_challenges',id=UUID(qr['challenge_id']))[0]
        import hashlib
        require(challenge['token_hash']==hashlib.sha256(qr['qr_token'].encode()).hexdigest() and challenge['consumed_at'] is None,'ACTUAL_QR_BINDING')
        swap,_=self.request('POST','/v1/device/verifications',dict(method='QR',credential=qr['qr_token']),{'X-Device-Key':self.private['device_keys']['S01']},expected=201)
        actual=self.rows('swap_transactions',id=UUID(swap['id']))[0]
        require(actual['customer_id']==demo_id('customer') and actual['station_id']==demo_id('S01') and actual['qr_challenge_id']==UUID(qr['challenge_id']) and actual['state']=='VERIFIED','ACTUAL_CREATED_SWAP_BINDING')
        swap,_=self.request('POST','/v1/swaps/'+swap['id']+'/reserve',dict(expected_version=swap['version']),tokens['customer'])
        require(swap['state']=='RESERVED','REAL_RESERVATION')
        self.request('POST','/v1/swaps/'+swap['id']+'/consent',dict(expected_version=swap['version'],quoted_amount_minor=swap['amount_minor'],currency='VND',accept=True),tokens['customer'],expected=202)
        self.swap=swap['id']

    def remaining_setup(self):
        tokens=self.tokens
        if read(self.output/'public.json').get('fresh_s1'):
            with self.source_boundary('before-swap-charge'):self.create_swap_charge()
        else:self.create_swap_charge()
        self.wait(lambda:self.rows('swap_transactions',id=UUID(self.swap))[0]['state']=='REVIEW_REQUIRED','actual NACK review',35)
        require(self.rows('payments',swap_id=UUID(self.swap))[0]['state']=='SUCCEEDED','REAL_CHARGE')
        require(len(self.rows('device_commands',swap_id=UUID(self.swap)))==1 and self.rows('device_commands',swap_id=UUID(self.swap))[0]['state']=='REJECTED','ZERO_MODEL_EFFECT_SETUP')
        self.url='/v1/swaps/'+self.swap+'/recovery'
        case,_=self.request('GET',self.url,headers=tokens['technician'])
        case,_=self.request('POST',self.url+'/evidence',dict(protocol_version='0.3',expected_version=case['version'],note='S1 legitimate predecessor',statement=dict(kind='BEGIN_OPERATION',purpose='VERIFY_NO_DELIVERY')),tokens['technician'])
        self.predecessor=case['operation']['operation_id'];self.context=case['operation']
        if read(self.output/'public.json').get('fresh_s1'):
            with self.source_boundary('before-predecessor-inspection'):
                publish(self.output/'inspections'/(self.predecessor+'.json'),dict(operation_id=self.predecessor))
        else:publish(self.output/'inspections'/(self.predecessor+'.json'),dict(operation_id=self.predecessor))
        self.wait(lambda:self.rows('recovery_attestations',operation_id=UUID(self.predecessor),source_kind='SIMULATOR'),'actual predecessor receipt',35)
        publish(self.output/'setup_complete.json',dict(swap=self.swap,predecessor=self.predecessor,context=self.context))

    def continue_partial_setup(self):
        """One exact QR-committed predecessor-free partial fixture; no replay."""
        from app.seed import demo_id
        packet=read(self.output/'public.json')
        require(packet.get('continuation_origin') is not None and self.config.run_id=='6db373d934f2','CONTINUATION_ONLY')
        self.launch('api0');self.launch('api1');self.launch('mock');self.launch('write_probe')
        self.tokens={}
        for name in ('technician','customer'):
            value,_=self.request('POST','/v1/auth/login',dict(username=name,password=self.private['passwords'][name]))
            self.tokens[name]={'Authorization':'Bearer '+value['access_token']}
        # Old bearer secrets were never retained; new authentication preserves
        # old sessions and audit rows rather than pretending to replay login.
        self.launch('sim')
        batch=self.wait(lambda:read(self.output/'first_batch_queued.json') if (self.output/'first_batch_queued.json').exists() else None,'complete newboot batch queued')
        events=self.rows('device_events',device_id=demo_id('device:S01'),boot_id=UUID(batch['boot_id']))
        historical=packet.get('recovery02_pending',[])
        current_ids=classify_boot_batch(events,batch,historical)
        require(all(0<=(datetime.now(timezone.utc)-v['observed_at']).total_seconds()<15 for v in events),'REAL_CURRENT_BATCH_FRESH')
        publish(self.output/'complete_boot_batch_verified.json',dict(current_boot=batch['boot_id'],current_ids=sorted(current_ids),historical_ids=historical,
            receipt_ids=batch['event_ids'],fresh_current_events=7,official_replay_unchanged=True))
        self.launch('device_worker');publish(self.output/'allow_first_settle.json',dict(pid=self.procs['device_worker'].pid))
        self.launch('payment_worker')
        def processed_current():
            rows=self.rows('device_events',device_id=demo_id('device:S01'),boot_id=UUID(batch['boot_id']))
            return rows if len(rows)==7 and all(v['accepted'] and v['processed_at'] for v in rows) else None
        current=self.wait(processed_current,'newboot processed')
        device=self.rows('devices',id=demo_id('device:S01'))[0]
        require(str(device['boot_id'])==batch['boot_id'] and device['last_seq']==6,'ACTUAL_CURRENT_BOOT_SEQUENCE')
        telemetry_ids={v['id'] for v in current if v['kind']=='TELEMETRY'}
        bms=[v for v in self.rows('battery_telemetry') if v['event_id'] in telemetry_ids]
        require(len(bms)==5 and all(v['quality_ok'] and 0<=(datetime.now(timezone.utc)-v['measured_at']).total_seconds()<15
            and 0<=(datetime.now(timezone.utc)-v['received_at']).total_seconds()<15 for v in bms),'ACTUAL_CURRENT_BMS_FRESH')
        publish(self.output/'current_boot_processed.json',dict(boot_id=batch['boot_id'],last_seq=device['last_seq'],accepted_ids=sorted(current_ids),
            BMS=[dict(event_id=v['event_id'],measured_at=v['measured_at'],received_at=v['received_at'],quality_ok=v['quality_ok']) for v in bms]))
        if historical:
            def old_processed():
                rows=[v for v in self.rows('device_events') if str(v['id']) in historical]
                return rows if len(rows)==7 and all(v['processed_at'] is not None for v in rows) else None
            old=self.wait(old_processed,'official historical event dispositions')
            require(all(not v['accepted'] and v['processing_error']=='EVENT_STALE_OR_FUTURE' for v in old),'EXACT_OLD_STALE_REJECTION')
            publish(self.output/'pending_reconciliation.json',dict(passed=True,old_events=[dict(id=str(v['id']),boot=str(v['boot_id']),seq=v['seq'],error=v['processing_error'],processed_at=v['processed_at']) for v in old],
                accepted_current_ids=sorted(current_ids),old_observed_timestamps_unchanged=True))
        require(self.rows('batteries',id=demo_id('S01:battery:2'))[0]['lifecycle']=='IN_SERVICE','PRESERVED_ACTIVE_PIN')
        for n in (1,2):require(self.rows('compartments',id=demo_id('S01:slot:'+str(n)))[0]['service_state']=='ACTIVE','PRESERVED_RESTORED_SLOT')
        publish(self.output/'continuation_refresh_verified.json',dict(boot=batch['boot_id'],batch_events=7,ACTIVATE_replayed=False,RESTORE_replayed=False,old_sessions_preserved=True))
        self.remaining_setup()

    def review_ready(self):
        from .s1_review_envelope import stable_projection,ENVELOPE
        from .adapter import digest
        expires=datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00'))
        self.wait(lambda:datetime.now(timezone.utc)>=expires,'natural120s expiry',125)
        with self.source_boundary('review-ready') as proof:
            facts=self.facts(self.swap);require(not facts['alerts'],'NO_SETUP_ALERTS')
            actor=self.policy.actor(self.tokens['technician']['Authorization'])
            self.policy.assignment(actor[0],str(__import__('app.seed',fromlist=['demo_id']).demo_id('S01')))
            self.review_facts=facts;self.review_proof=proof;self.review_actor=actor
            publish(self.output/'review_before.json',facts);publish(self.output/'review_source.json',proof)
            publish(self.output/'REVIEW_DOMAIN_READY.json',dict(envelope=ENVELOPE,stable_projection_sha256=digest(stable_projection(facts,proof)),
                actor=actor,case_version=facts['recovery_cases'][0]['version'],predecessor=self.predecessor,natural_expiry_observed=True,
                telemetry_remains_running=True,allowed_changes='sameboot official source events + matching processing audits/observationversions only'))

    def revalidate_final_review(self):
        from .s1_review_envelope import revalidate_review
        import sqlite3,hashlib
        with sqlite3.connect((self.ledgers/'S01.sqlite3').as_uri()+'?mode=ro',uri=True) as ledger:proof=self.policy.eligible(ledger)
        require(self.policy.actor(self.tokens['technician']['Authorization'])==self.review_actor,'REVIEW_ACTOR_SESSION_CHANGED')
        from app.seed import demo_id
        self.policy.assignment(self.review_actor[0],str(demo_id('S01')))
        result=revalidate_review(self.review_facts,self.frozen_before,self.review_proof,proof)
        result.update(ready_sha256=hashlib.sha256((self.output/'READY_FOR_FINAL_REVIEW.json').read_bytes()).hexdigest(),
            review_before_sha256=hashlib.sha256((self.output/'review_before.json').read_bytes()).hexdigest(),
            actual_race_before_sha256=hashlib.sha256((self.output/'race_before.json').read_bytes()).hexdigest(),
            approval_sha256=hashlib.sha256((self.output/'FINAL_REVIEW_APPROVAL.json').read_bytes()).hexdigest(),fresh_until=proof['fresh_until'])
        publish(self.output/'FINAL_DYNAMIC_REVALIDATION.json',result);publish(self.output/'race_source.json',proof)
        self.race_fresh_until=proof['fresh_until']

    def freeze_race_prestate(self,wait_expiry=True):
        # Natural clock, no mutations of timestamps or approved TTL.
        expires=datetime.fromisoformat(self.context['expires_at'].replace('Z','+00:00'))
        if wait_expiry:self.wait(lambda:datetime.now(timezone.utc)>=expires,'natural120s expiry',125)
        require(datetime.now(timezone.utc)>=expires,'NATURAL_EXPIRY_REQUIRED')
        publish(self.output/'pause_sim.json',{})
        self.wait(lambda:(self.output/'sim_paused.json').exists(),'sim pause')
        self.wait(lambda:not [x for x in self.rows('device_events') if not x['processed_at'] and x['processing_error']!='SIMULATION_SEED_UNVERIFIED'],'worker drain')
        publish(self.output/'pause_workers.json',{})
        for kind in ('device_worker','payment_worker'):self.wait(lambda:(self.output/(kind+'_paused.json')).exists(),'worker pause')
        before=self.facts(self.swap);publish(self.output/'race_before.json',before)
        case=self.rows('recovery_cases',swap_id=UUID(self.swap))[0]
        body=dict(protocol_version='0.3',expected_version=case['version'],note='S1 competing successor',statement=dict(kind='BEGIN_OPERATION',purpose='VERIFY_NO_DELIVERY',predecessor_id=self.predecessor))
        self.frozen_before=before;self.frozen_body=body
        publish(self.output/'RACE_PRESTATE_READY.json',dict(case_version=case['version'],swap=self.swap,predecessor=self.predecessor,expires_at=self.context['expires_at'],body_hash=__import__('tools.g6_business.s1_scope',fromlist=['body_hash']).body_hash(body),eligible_by_real_clock=True))

    def race(self,observer):
        require(hasattr(self,'frozen_before') and hasattr(self,'frozen_body'),'FROZEN_PRESTATE_REQUIRED')
        self.s.check_required()
        if read(self.output/'public.json').get('fresh_s1'):require((self.race_fresh_until-datetime.now(timezone.utc)).total_seconds()>6,'RACE_FRESHNESS_BUDGET')
        before=self.frozen_before;body=self.frozen_body
        publish(self.output/'race_intent.json',dict(body=body,retries=0))
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.request,'POST',self.url+'/evidence',body,self.tokens['technician'],0,200)
            holder=self.wait(lambda:read(self.output/'barrier.json') if (self.output/'barrier.json').exists() else None,'successor SQL barrier',3)
            require(holder['pid']==self.procs['api0'].pid,'HOLDER_SERVER_PID')
            second=pool.submit(self.request,'POST',self.url+'/evidence',body,self.tokens['technician'],1,409)
            locks=self.wait(lambda:observer(holder['pg_pid']),'actual PG blocked waiter',2)
            require(all(x['pid']!=holder['pg_pid'] and x['wait_event_type']=='Lock' for x in locks),'REAL_LOCK_OVERLAP')
            trace=self.wait(lambda:next((e for e in self.s.events(self.procs['api1']) if e['event']=='request_transaction' and any(e['pg_pid']==x['pid'] for x in locks)),None),'waiter actual API request',.5)
            require(trace['pid']==self.procs['api1'].pid and trace['request_id'] is not None,'WAITER_SERVER_REQUEST')
            publish(self.output/'locks.json',dict(holder=holder,waiters=locks));publish(self.output/'release.json',{})
            winner,wid=first.result(timeout=6);loser,lid=second.result(timeout=6)
        require(holder['request_id']==wid and trace['request_id']==lid,'EXACT_REQUEST_PG_LINK')
        require(loser['code']=='VERSION_CONFLICT','LOSER_ORACLE')
        after=self.facts(self.swap);publish(self.output/'race_after.json',after)
        from .s1_oracle import assert_race
        assertions=assert_race(before,after,self.predecessor,winner,self.requests[wid],self.requests[lid])
        publish(self.output/'race_result.json',dict(passed=True,winner_request=wid,loser_request=lid,holder=holder,locks=locks,assertions=assertions))
        successor=winner['operation']['operation_id']
        publish(self.output/'inspections'/(successor+'.json'),dict(operation_id=successor))
        publish(self.output/'resume_sim.json',{})
        batch=self.wait(lambda:read(self.output/'handover_batch_queued.json') if (self.output/'handover_batch_queued.json').exists() else None,'post-race fresh full batch')
        from app.seed import demo_id
        events=self.rows('device_events',device_id=demo_id('device:S01'),boot_id=UUID(batch['boot_id']))
        selected=[v for v in events if str(v['id']) in batch['event_ids']]
        require(len(selected)==7 and sum(v['kind']=='TELEMETRY' for v in selected)==5,'HANDOVER_COMPLETE_FRESH_BATCH')
        publish(self.output/'resume_workers.json',{});publish(self.output/'allow_handover_settle.json',{})
        self.wait(lambda:self.rows('recovery_attestations',operation_id=UUID(successor),source_kind='SIMULATOR'),'actual successor fence handover',35)
        publish(self.output/'pause_after_handover.json',{})
        self.wait(lambda:(self.output/'sim_handover_paused.json').exists(),'handover sim pause')
        self.wait(lambda:not [x for x in self.rows('device_events') if not x['processed_at'] and x['processing_error']!='SIMULATION_SEED_UNVERIFIED'],'handover worker drain')
        publish(self.output/'pause_workers_after.json',{})
        for kind in ('device_worker','payment_worker'):self.wait(lambda:(self.output/(kind+'_handover_paused.json')).exists(),'handover worker pause')
        final=self.facts(self.swap);publish(self.output/'fence_handover_after.json',final)
        from .s1_oracle import assert_handover
        handover=assert_handover(after,final,self.predecessor,successor)
        publish(self.output/'handover_assertions.json',handover)
        return assertions

    def close(self,success):
        from .adapter import atomic_json
        from .s1_failure import read_journal,exception_info,failure_report
        completed=False;errors=[];first_error=None
        try:
            if success:
                for kind in ('sim','payment_worker','device_worker','mock','api1','api0'):
                    if kind in self.procs:self.s.stop_integration(self.procs[kind])
                self.s.finish();completed=True
        except Exception as error:first_error=error;errors.append(dict(phase='normal_close',error=exception_info(error)))
        if not completed:
            try:self.s.terminate_remaining()
            except Exception as error:
                if first_error is None:first_error=error
                errors.append(dict(phase='owned_abort',error=exception_info(error)))
        for client in self.clients:
            try:client.close()
            except Exception as error:errors.append(dict(phase='client_close',error=exception_info(error)))
        try:self.s.stop_monitor()
        except Exception as error:errors.append(dict(phase='monitor_join',error=exception_info(error)))
        journal_errors=[];records=[]
        try:records,journal_errors=read_journal(self.s.output,self.config.run_id,os.getpid())
        except Exception as error:errors.append(dict(phase='journal_read',error=exception_info(error)))
        errors.extend(self.s.abort_errors)
        waits_complete=set(self.s.owned)==self.s.exits
        incomplete=bool(errors or journal_errors or self.s.journal_failure or not waits_complete)
        self.teardown_errors=errors
        summary=dict(success=completed and not incomplete,status='INCOMPLETE' if incomplete else 'COMPLETED' if completed else 'FAILED',
            events=records,malformed_records=journal_errors,journal_failure=self.s.journal_failure,secondary_errors=errors,
            actual_abort_records=self.s.abort_records,all_owned_waited=waits_complete)
        try:atomic_json(self.output/'S1_PROCESS_LIFECYCLE.json',summary)
        except Exception as error:
            self.teardown_errors.append(dict(phase='lifecycle_publication',error=exception_info(error)))
            summary['success']=False;summary['status']='INCOMPLETE'
            failure_report(self.output,'LIFECYCLE_EXPORT_FAILURE',dict(summary=summary,error=exception_info(error)));incomplete=True
            if first_error is None:first_error=error
        if first_error is not None:raise first_error
        require(not incomplete,'S1_LIFECYCLE_INCOMPLETE')
