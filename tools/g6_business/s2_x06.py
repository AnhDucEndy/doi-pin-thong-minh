"""Finite X06 extension of the existing Slice/lifecycle; no generic launcher."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4
import contextvars
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time

from .adapter import require, Denied
from .s1_vertical import Policy as BasePolicy, read, publish, ROOT
from .s1_runner import Slice, Processes
from .s1_scope import child_environment, body_hash
from .s1_responses import refund_response_capture, validate_response


class Policy(BasePolicy):
    def eligible(self,ledger):
        from .s2_sources import collect
        return collect(self,ledger)

    def route(self,method,path,body,authorization):
        from app.seed import demo_id
        from psycopg import sql
        if (method,path)==('GET','/health'):return []
        if (method,path)==('POST','/v1/auth/login'):
            require(set(body)=={'username','password'} and body['username'] in self.private['passwords']
                and hmac.compare_digest(body['password'],self.private['passwords'][body['username']]),'S2_LOGIN')
            return []
        if (method,path)==('POST','/v1/device/verifications'):
            require(set(body)=={'method','credential'} and body['method']=='QR','S2_QR_VERIFICATION');return []
        actor=self.actor(authorization)
        if (method,path)==('POST','/v1/qr-challenges'):
            require(actor[1]=='CUSTOMER' and body=={'station_id':str(demo_id('S01'))},'S2_QR');return actor
        match=re.fullmatch(r'/v1/(batteries|compartments)/([a-f0-9-]{36})/actions',path)
        if match:
            allowed=({str(demo_id('S01:battery:2'))} if match[1]=='batteries' else
                {str(demo_id('S01:slot:1')),str(demo_id('S01:slot:2'))})
            require(method=='POST' and actor[1]=='TECHNICIAN' and match[2] in allowed
                and body.get('action')==('ACTIVATE' if match[1]=='batteries' else 'RESTORE'),'S2_SETUP_ASSET')
            self.owned(match[1],match[2]);self.assignment(actor[0],str(demo_id('S01')));return actor
        match=re.fullmatch(r'/v1/payments/([a-f0-9-]{36})/refund',path)
        if match:
            from app.api.refunds import ReasonAction
            require(method=='POST' and actor[1]=='ADMIN','S2_ADMIN');ReasonAction.model_validate(body)
            self.owned('payments',match[1]);return actor
        match=re.fullmatch(r'/v1/swaps/([a-f0-9-]{36})(/reserve|/consent|/recovery|/recovery/evidence|/recovery/confirmations|/recovery/settle)?',path)
        require(match is not None,'S2_ROUTE');identity,suffix=match.groups();self.owned('swap_transactions',identity)
        rows=self.query(sql.SQL('SELECT customer_id,station_id FROM {}.swap_transactions WHERE id=%s').format(sql.Identifier(self.config.schema)),(UUID(identity),))
        require(len(rows)==1 and len(rows[0])==2,'S2_SWAP_PROJECTION');customer,station=rows[0]
        if suffix in ('/reserve','/consent'):
            require(method=='POST' and actor[1]=='CUSTOMER' and str(customer)==actor[0],'S2_SWAP_OWNER');return actor
        if suffix=='/recovery' and method=='GET':
            require(actor[1]=='TECHNICIAN','S2_RECOVERY_READER');self.assignment(actor[0],str(station));return actor
        from app.api.recovery_schemas import StructuredEvidence,StructuredSettlement,CustomerConfirmation
        require(method=='POST','S2_METHOD')
        if suffix=='/recovery/confirmations':
            CustomerConfirmation.model_validate(body)
            require(actor[1]=='CUSTOMER' and actor[0]==str(customer),'S2_CUSTOMER');statement=body
        else:
            require(actor[1]=='TECHNICIAN','S2_TECHNICIAN');self.assignment(actor[0],str(station))
            if suffix=='/recovery/settle':StructuredSettlement.model_validate(body);statement=body
            else:
                require(suffix=='/recovery/evidence','S2_MUTATION_PATH')
                StructuredEvidence.model_validate(body);statement=body['statement']
                if statement['kind']=='BEGIN_OPERATION':
                    require(read(self.output/'S2_EXECUTION_MANIFEST.json')['index']==1
                        and statement['purpose']=='VERIFY_NEW_DELIVERY','S2_FINITE_LEGACY_PURPOSE');return actor
                require(statement['kind']=='TECHNICIAN_ATTEST','S2_IMPLEMENTED_STATEMENT')
        op=self.query(sql.SQL('SELECT swap_id,context_hash,created_by FROM {}.recovery_operations WHERE id=%s').format(sql.Identifier(self.config.schema)),(UUID(statement['operation_id']),))
        require(len(op)==1 and str(op[0][0])==identity,'S2_OWNED_OPERATION')
        if 'context_hash' in statement:require(statement['context_hash']==op[0][1],'S2_CONTEXT')
        if actor[1]=='TECHNICIAN':require(str(op[0][2])==actor[0],'S2_CREATOR')
        return actor

    def incoming(self,method,path,query,body,headers):
        if path=='/v1/device/recovery-observations':
            from app.api.recovery_schemas import DeviceObservation
            require(method=='POST' and not query and hmac.compare_digest(headers.get('x-device-key',''),self.private['device_keys']['S01']),'S2_DEVICE')
            DeviceObservation.model_validate(body)
            from psycopg import sql
            rows=self.query(sql.SQL('SELECT station_id FROM {}.recovery_operations WHERE id=%s').format(sql.Identifier(self.config.schema)),(UUID(body['operation_id']),))
            from app.seed import demo_id
            require(rows==[(demo_id('S01'),)],'S2_DEVICE_OPERATION');return ['DEVICE_S01']
        # Official legacy service rechecks actual Technician identity; no mutable
        # route is granted by this read-only service caller exception.
        if method=='GET' and (path=='/v1/me' or re.fullmatch(r'/v1/swaps/[a-f0-9-]{36}/recovery',path)) and headers.get('x-device-key'):
            require(not query and hmac.compare_digest(headers['x-device-key'],self.private['device_keys']['S01']),'S2_SERVICE_DEVICE')
            actor=self.actor(headers.get('authorization',''));require(actor[1]=='TECHNICIAN','S2_SERVICE_TECH')
            from app.seed import demo_id
            self.assignment(actor[0],str(demo_id('S01')))
            if path!='/v1/me':self.route(method,path,body,headers.get('authorization',''))
            return actor
        return super().incoming(method,path,query,body,headers)

    def response(self,request,response):
        if request.url.path=='/v1/me':
            require(response.status_code==200 and response.json().get('role')=='TECHNICIAN','S2_SERVICE_ME');return
        if request.url.path.endswith('/recovery'):
            require(response.status_code==200 and type(response.json().get('version')) is int,'S2_SERVICE_CASE');return
        return super().response(request,response)


def install_hooks(output,kind,record,scope):
    from sqlalchemy import event,text
    from sqlalchemy.orm import Session
    from app.application import assets
    original=assets.station_lock
    def station(session,db,station_id):
        rid=scope.get()
        if rid and not session.info.get('s2_transaction'):
            facts=dict(request_id=rid,pg_pid=session.scalar(text('SELECT pg_backend_pid()')),
                xid=session.scalar(text('SELECT txid_current()')),pid=os.getpid())
            session.info['s2_transaction']=facts
            record(dict(event='s2_before_station',**facts))
        result=original(session,db,station_id)
        if rid and not session.info.get('s2_lock_recorded'):
            session.info['s2_lock_recorded']=True;facts=session.info['s2_transaction']
            record(dict(event='s2_station_acquired',**facts))
            grant=read(Path(output)/'grants'/(rid+'.json'))
            for armfile in sorted((Path(output)/'barriers').glob('arm-*.json')):
                arm=read(armfile)
                if arm['kind']==kind and arm['body_hash']==grant['body_hash'] and arm['key_hash']==grant['idem_hash']:
                    target=Path(output)/'barriers'/('held-'+arm['id']+'.json')
                    require(not target.exists(),'S2_BARRIER_REUSE');publish(target,facts)
                    deadline=time.monotonic()+3
                    while not (Path(output)/'barriers'/('release-'+arm['id']+'.json')).exists():
                        require(time.monotonic()<deadline,'S2_SHORT_BARRIER_TIMEOUT');time.sleep(.01)
        return result
    assets.station_lock=station
    for name in ('after_commit','after_rollback'):
        def ended(session,outcome=name):
            if session.info.get('s2_transaction'):
                record(dict(event='s2_transaction_end',outcome=outcome,
                    utc=datetime.now(timezone.utc).isoformat(),**session.info['s2_transaction']))
        event.listen(Session,name,ended)


class S2Processes(Processes):
    def launch_integration(self,kind):
        self.check_required()
        require(kind in ('api0','api1','mock','device_worker','payment_worker','sim','write_probe')
            and kind not in self.kinds.values(),'S2_ENTRYPOINT')
        private=read(self.integration_output/'private_s1.json')
        env=child_environment(self.config,private['runtime_password'],os.environ)
        script=self.root/'tools/g6_business/s2_child.py'
        stdout=(self.output/(kind+'.stdout.log')).open('xb');stderr=(self.output/(kind+'.stderr.log')).open('xb')
        command=[sys._base_executable,'-I','-B',str(script),str(self.integration_output),kind]
        p=subprocess.Popen(command,cwd=self.output,env=env,stdout=stdout,stderr=stderr,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        with self.record_lock:self.owned[p.pid]=p;self.kinds[p.pid]=kind;self.logs[p.pid]=(stdout,stderr)
        self.record(dict(event='s2_start',pid=p.pid,parent_pid=os.getpid(),kind=kind,command=command,
            source_hash=hashlib.sha256(script.read_bytes()).hexdigest(),environment_keys=sorted(env)))
        return p


class X06Slice(Slice):
    def __init__(self,output,config):
        from .s2_profile import Profile
        p=Profile.load(output);require(p.manifest['index']==1,'S2_SCENARIO_NOT_IMPLEMENTED')
        self.output=Path(output);self.config=config;self.private=read(self.output/'private_s1.json')
        self.ledgers=self.output/'ledgers';self.requests={};self.procs={}
        self.s=S2Processes(ROOT,self.output,config);self.policy=Policy(self.output,config,self.private,self.s.record)
        import httpx
        self.clients=[httpx.Client(base_url='http://127.0.0.1:'+str(port),trust_env=False,follow_redirects=False,timeout=6) for port in config.ports[:2]]

    def setup(self):
        from app.seed import demo_id
        from .s1_runner import classify_boot_batch
        self.launch('api0');self.launch('api1');self.launch('mock');self.launch('write_probe')
        self.tokens={}
        for name in ('technician','customer','admin'):
            value,_=self.request('POST','/v1/auth/login',dict(username=name,password=self.private['passwords'][name]))
            self.tokens[name]={'Authorization':'Bearer '+value['access_token']}
        self.launch('sim')
        batch=self.wait(lambda:read(self.output/'first_batch_queued.json') if (self.output/'first_batch_queued.json').exists() else None,'S2 full fresh boot batch')
        events=self.rows('device_events',device_id=demo_id('device:S01'),boot_id=UUID(batch['boot_id']))
        classify_boot_batch(events,batch,[])
        self.launch('device_worker');publish(self.output/'allow_first_settle.json',{})
        self.launch('payment_worker')
        def snapshot():
            rows=[r for r in self.rows('device_events',device_id=demo_id('device:S01'),kind='SNAPSHOT') if r['accepted'] and r['processed_at']]
            return max(rows,key=lambda r:r['observed_at']) if rows else None
        snap=self.wait(snapshot,'S2 accepted fresh snapshot')
        self.wait(lambda:any(r['quality_ok'] and r['measured_at']>=snap['observed_at'] for r in self.rows('battery_telemetry',battery_id=demo_id('S01:battery:2'))),'S2 actual new pin BMS')
        pin=self.rows('batteries',id=demo_id('S01:battery:2'))[0]
        self.request('POST','/v1/batteries/'+str(pin['id'])+'/actions',dict(expected_version=pin['version'],action='ACTIVATE',reason='Actual current BMS',evidence_event_id=str(snapshot()['id'])),self.tokens['technician'])
        for n in (1,2):
            slot=self.rows('compartments',id=demo_id('S01:slot:'+str(n)))[0]
            self.request('POST','/v1/compartments/'+str(slot['id'])+'/actions',dict(expected_version=slot['version'],action='RESTORE',reason='Actual model snapshot',evidence_event_id=str(snapshot()['id'])),self.tokens['technician'])
        self.remaining_setup()

    def request(self,method,path,body=None,headers=None,api=0,expected=200):
        require(not getattr(self,'dispatch_stopped',False),'S2_DISPATCH_STOPPED');self.s.check_required()
        body=body or {};headers=dict(headers or {})
        if method=='POST':headers.setdefault('Idempotency-Key',str(uuid4()))
        rid=self.policy.grant(method,path,body,headers);headers['X-S1-Request-ID']=rid
        packet=read(self.output/'grants'/(rid+'.json'))
        self.requests[rid]=dict(request_id=rid,method=method,path=path,body_hash=packet['body_hash'],key_hash=packet['idem_hash'],actor=packet['actor'])
        self.s.record(dict(event='controller_dispatch',request_id=rid,api=api,method=method,path=path,utc=datetime.now(timezone.utc).isoformat()))
        response=self.clients[api].request(method,path,json=body if method=='POST' else None,headers=headers);value=response.json()
        captured=refund_response_capture(method,path,response.status_code,value)
        if captured:publish(self.output/('refund-public-response-'+rid+'.json'),captured)
        self.s.record(dict(event='controller_response',request_id=rid,status=response.status_code,
            error_code=value.get('code') if isinstance(value,dict) else None))
        if isinstance(expected,tuple):
            require(response.status_code==expected[0] and value.get('code')==expected[1],'S2_EXACT_REFUSAL')
        elif '/recovery' in path:
            require(response.status_code==expected,'S2_HTTP:'+str(response.status_code)+':'+str(value.get('code')))
            if path.endswith('/confirmations'):
                require(value['accepted'] and value['confirmed']==body['confirm'] and value['operation_id']==body['operation_id'],'S2_CONFIRMATION')
            else:require(type(value.get('version')) is int and value['version']>0,'S2_CASE_RESPONSE')
        else:validate_response(method,path,response.status_code,value,expected,body)
        return value,rid

    def remaining_setup(self):
        self.create_swap_charge();self.url='/v1/swaps/'+self.swap+'/recovery'
        self.wait(lambda:len(self.rows('device_commands',swap_id=UUID(self.swap)))==2,'actual return then supply',60)
        self.wait(lambda:(self.output/'LATE_PICKUP_EVENTS.json').exists(),'actual pickup withheld',30)
        commands=self.rows('device_commands',swap_id=UUID(self.swap));supply=next(c for c in commands if c['kind']=='OPEN_SUPPLY')
        expiry=supply['created_at']+timedelta(seconds=60)
        self.wait(lambda:datetime.now(timezone.utc)>expiry,'original physical60 expiry',65)
        self.wait(lambda:self.rows('device_commands',id=supply['id'])[0]['state']=='UNKNOWN','Backend original UNKNOWN',15)
        publish(self.output/'release-late-events.json',dict(command_id=str(supply['id'])))
        self.wait(lambda:(self.output/'LATE_EVENTS_DELIVERED.json').exists(),'original late events disposed',20)
        require(self.rows('swap_transactions',id=UUID(self.swap))[0]['state']=='REVIEW_REQUIRED','S2_REAL_REVIEW')
        require(next(c for c in commands if c['kind']=='OPEN_RETURN')['state']=='OBSERVED','S2_ACCEPTED_OLD_RETURN')
        publish(self.output/'setup_complete.json',dict(scenario='VERIFY_NEW_DELIVERY',swap=self.swap,
            original_supply_command=str(supply['id']),natural_physical_expiry=expiry,physical_effects=2))

    def execute_reviewed(self):
        from .s2_profile import source_hashes,Profile,fresh_window
        self.setup()
        # Existing lifecycle/bootstrap primitives, with distinct S2 binding.
        with self.source_boundary('s2-ready') as source:before=self.facts(self.swap)
        sha=lambda name:hashlib.sha256((self.output/name).read_bytes()).hexdigest()
        publish(self.output/'READY_FOR_FINAL_REVIEW.json',dict(passed=True,scenario='VERIFY_NEW_DELIVERY',
            source_hashes=source_hashes(),fixture=self.config.run_id,setup_sha256=sha('setup_complete.json'),
            stable_before=before,source=source,phase='BEFORE_READONLY_OPERATION_AND_CURRENT_PROOF',
            required_live_revalidation=True))
        end=time.monotonic()+180
        self.wait(lambda:(self.output/'FINAL_REVIEW_APPROVAL.json').exists(),'independent final execution review',180)
        gate=read(self.output/'FINAL_REVIEW_APPROVAL.json');fresh_window(gate,180)
        require(gate['verdict']=='PASS' and gate['reviewer']=='independent_setup_review'
            and gate['fixture']==self.config.run_id and gate['source_hashes']==source_hashes()
            and gate['ready_sha256']==sha('READY_FOR_FINAL_REVIEW.json')
            and gate['manifest_sha256']==sha('S2_EXECUTION_MANIFEST.json'),'S2_FINAL_REVIEW_BINDING')
        atomic={k:self.rows(k) for k in ('payments','batteries','resource_reservations','device_commands')}
        require(all(atomic[k]==before[k] for k in atomic),'S2_POST_REVIEW_STABLE_STATE')
        publish(self.output/'EXECUTION_CONSUMED.json',dict(authorization_id=gate['authorization_id'],
            source_hashes=source_hashes(),ready_sha256=sha('READY_FOR_FINAL_REVIEW.json'),executions=1))
        return self.delivery_order()

    def delivery_order(self):
        with self.source_boundary('s2-begin'):
            case=self.rows('recovery_cases')[0]
            value,_=self.request('POST',self.url+'/evidence',dict(expected_version=case['version'],note='Actual new-pin possession inspection',
                statement=dict(kind='BEGIN_OPERATION',purpose='VERIFY_NEW_DELIVERY')),self.tokens['technician'])
            op=value['active_operation'];publish(self.output/'service-actor.json',dict(authorization=self.tokens['technician']['Authorization']))
            publish(self.output/'inspections'/(op['id']+'.json'),dict(operation_id=op['id']))
        self.wait(lambda:(self.output/('receipt-published-'+op['id']+'.json')).exists(),'actual legacy SIM observation',25)
        with self.source_boundary('s2-current-proof-and-chain') as source:
            sim=self.rows('recovery_attestations',operation_id=UUID(op['id']),source_kind='SIMULATOR')[0]
            require(sim['payload']['result']=='OBSERVED' and sim['payload']['actual_serial']==op['expected_serial'],'S2_POSSESSION_OBSERVED')
            case=self.rows('recovery_cases')[0]
            self.request('POST',self.url+'/evidence',dict(expected_version=case['version'],note='Actual inspected serial',
                statement=dict(kind='TECHNICIAN_ATTEST',operation_id=op['id'],context_hash=op['context_hash'],actual_serial=sim['payload']['actual_serial'],observation='CONFIRM')),self.tokens['technician'])
            self.request('POST',self.url+'/confirmations',dict(operation_id=op['id'],context_hash=op['context_hash'],confirm=True),self.tokens['customer'],expected=201)
            pre=self.facts(self.swap);proofs=self.rows('recovery_attestations',operation_id=UUID(op['id']))
            now=datetime.now(timezone.utc)
            require(len(proofs)==3 and all(0<=(now-p[k]).total_seconds()<15 for p in proofs for k in ('observed_at','received_at')),'S2_CURRENT_THREE_PROOFS')
            publish(self.output/'ACTUAL_PRE_EXECUTION_REVALIDATION.json',dict(source=source,proof_ids=[p['id'] for p in proofs],
                sessions={k:self.policy.actor(self.tokens[k]['Authorization']) for k in ('technician','customer','admin')},before=pre,at=now))
            body=dict(expected_version=pre['recovery_cases'][0]['version'],operation_id=op['id'],resolution_note='Verified positive delivery; no further actuation')
            self.chain(body)
            post=self.facts(self.swap);self.assert_delivery(pre,post,op)
        publish(self.output/'ACTUAL_VERIFICATION.json',dict(passed=True,before=pre,after=post,request_bindings=self.requests))
        return dict(delivery_completed=True,three_request_both_orders=True,provider_refund_effects=0)

    def arm(self,identifier,kind,path,body,key):
        publish(self.output/'barriers'/('arm-'+identifier+'.json'),dict(id=identifier,kind=kind,
            path=path,body_hash=body_hash(body),key_hash=hashlib.sha256(key.encode()).hexdigest()))

    def wait_pg(self,holder):
        import psycopg
        from .s2_profile import Profile
        _,admin=Profile.load(self.output).authority()
        def observe():
            with psycopg.connect(**admin,autocommit=True,options='-cdefault_transaction_read_only=on -cstatement_timeout=1000') as db:
                rows=db.execute('SELECT pid,backend_xid::text,wait_event_type,wait_event,pg_blocking_pids(pid) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))',(holder['pg_pid'],)).fetchall()
            return rows
        rows=self.wait(observe,'actual station PG waiter',1.5)
        require(len(rows)==1 and holder['pg_pid'] in rows[0][4],'S2_EXACT_PG_WAITER')
        return rows

    def chain(self,settle_body):
        payment=self.rows('payments')[0];path='/v1/payments/'+str(payment['id'])+'/refund'
        admin_body=dict(expected_version=payment['version'],reason='X06 Admin applicability check')
        a,b,c=[str(uuid4()) for _ in range(3)]
        self.arm('admin-first','api0',path,admin_body,a);self.arm('legacy','api1',self.url+'/settle',settle_body,b)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.request,'POST',path,admin_body,{**self.tokens['admin'],'Idempotency-Key':a},0,(422,'REFUND_EVIDENCE_REQUIRED'))
            h0=self.wait(lambda:read(self.output/'barriers/held-admin-first.json') if (self.output/'barriers/held-admin-first.json').exists() else None,'Admin station holder',2)
            positive=pool.submit(self.request,'POST',self.url+'/settle',settle_body,{**self.tokens['technician'],'Idempotency-Key':b},1,200)
            w1=self.wait_pg(h0);publish(self.output/'barriers/release-admin-first.json',{})
            first_result=first.result(timeout=2)
            h1=self.wait(lambda:read(self.output/'barriers/held-legacy.json') if (self.output/'barriers/held-legacy.json').exists() else None,'legacy station holder',2)
            last=pool.submit(self.request,'POST',path,admin_body,{**self.tokens['admin'],'Idempotency-Key':c},0,(422,'REFUND_EVIDENCE_REQUIRED'))
            w0=self.wait_pg(h1);publish(self.output/'barriers/release-legacy.json',{})
            positive_result=positive.result(timeout=2);last_result=last.result(timeout=2)
        publish(self.output/'TRANSACTION_EVIDENCE.json',dict(admin_holder=h0,legacy_waiter=w1,
            legacy_holder=h1,admin_waiter=w0,requests=[first_result[1],positive_result[1],last_result[1]],
            expected_outcomes=['after_rollback','after_commit','after_rollback']))
        self.chain_requests=[first_result[1],positive_result[1],last_result[1]]
        self.positive_response=positive_result[0]
        publish(self.output/'settlement-public-response.json',dict(source='ACTUAL_PARSED_HTTP_RESPONSE',
            response_sha256=body_hash(positive_result[0]),case_id=positive_result[0]['id'],
            version=positive_result[0]['version'],state=positive_result[0]['state'],operation_id=positive_result[0]['active_operation']['id']))

    def assert_delivery(self,pre,post,op):
        require(pre['payments']==post['payments'] and post['payments'][0]['state']=='SUCCEEDED','S2_PAYMENT_UNCHANGED')
        case,swap=post['recovery_cases'][0],post['swap_transactions'][0]
        require(case['version']==pre['recovery_cases'][0]['version']+1 and case['state']=='RESOLVED'
            and case['new_pin_delivered']=='YES' and case['old_pin_settled'] is True
            and swap['state']=='COMPLETED' and swap['version']==pre['swap_transactions'][0]['version']+1,'S2_NUMERIC_COMPLETION')
        require(post['device_commands']==pre['device_commands'],'S2_ORIGINAL_COMMANDS_IMMUTABLE')
        require(len(post['resource_reservations'])==3 and all(h['released_at'] for h in post['resource_reservations']),'S2_TERMINAL_HOLDS')
        require(not any(post[t] for t in ('refunds','refund_attempts','refund_certificate_redemptions','refund_eligibility_certificates'))
            and not [o for o in post['outbox_messages'] if o['kind']=='REFUND'],'S2_ZERO_FINANCIAL_CHILDREN')
        audits=[a for a in post['audit_events'] if a['id'] not in {r['id'] for r in pre['audit_events']}]
        require(len(audits)==1 and audits[0]['action']=='MANUAL_RECOVERY_SETTLED','S2_EXACT_SETTLEMENT_AUDIT')
        audit=audits[0];before_snapshot=audit['before_data']['recovery_snapshot'];after_snapshot=audit['after_data']['recovery_snapshot']
        require(audit['actor_type']=='USER' and audit['actor_id']==str(case['assigned_to'])
            and audit['aggregate_type']=='recovery' and audit['aggregate_id']==case['id']
            and audit['correlation_id']==swap['id']
            and before_snapshot['case']['version']==pre['recovery_cases'][0]['version']
            and before_snapshot['case']['new_pin_delivered']==pre['recovery_cases'][0]['new_pin_delivered']
            and before_snapshot['swap']['state']==pre['swap_transactions'][0]['state']
            and after_snapshot['case']['version']==case['version'] and after_snapshot['case']['new_pin_delivered']=='YES'
            and after_snapshot['swap']['state']=='COMPLETED' and after_snapshot['swap']['version']==swap['version']
            and audit['after_data']['operation_id']==op['id']
            and set(audit['after_data']['attestation_ids'])=={str(r['id']) for r in pre['recovery_attestations']}
            and audit['after_data']['reconciled_command_ids']==[str(r['id']) for r in pre['device_commands'] if r['kind']=='OPEN_SUPPLY']
            and audit['after_data']['old_custody_changed'] is False and audit['after_data']['new_custody_changed'] is True,'S2_AUDIT_ACTUAL_VALUES')
        before_ids={(r['principal'],r['route'],r['key']) for r in pre['idempotency_records']}
        idem=[r for r in post['idempotency_records'] if (r['principal'],r['route'],r['key']) not in before_ids]
        require(len(idem)==1 and idem[0]['response_status']==200,'S2_ONE_SUCCESS_IDEMPOTENCY')
        request=self.requests[self.chain_requests[1]]
        require(idem[0]['principal']==request['actor'][0] and idem[0]['route']=='POST '+self.url+'/settle'
            and hashlib.sha256(str(idem[0]['key']).encode()).hexdigest()==request['key_hash']
            and idem[0]['request_hash']==request['body_hash']
            and idem[0]['response_body_sha256']==body_hash(self.positive_response),'S2_EXACT_IDEMPOTENCY_BINDING')
        new=next(p for p in post['batteries'] if p['id']==swap['new_battery_id'])
        require(new['location_kind']=='CUSTOMER' and new['holder_user_id']==swap['customer_id'] and new['compartment_id'] is None,'S2_CORRECT_NEW_HOLDER')
        oldnew=next(p for p in pre['batteries'] if p['id']==new['id'])
        require(new['version']==oldnew['version']+1 and all(p==next(q for q in pre['batteries'] if q['id']==p['id']) for p in post['batteries'] if p['id']!=new['id']),'S2_OTHER_CUSTODY_UNCHANGED')
        operation=next(r for r in post['recovery_operations'] if str(r['id'])==op['id'])
        require(operation['consumed_at'] is not None and operation['cancelled_at'] is None
            and operation['expires_at']==next(r for r in pre['recovery_operations'] if r['id']==operation['id'])['expires_at'],'S2_EXACT_CONSUMPTION')
        require(all(h['released_at']==swap['closed_at'] for h in post['resource_reservations'])
            and len(post['charges'])==len(pre['charges'])==1,'S2_CHARGE_AND_TERMINAL_RELEASE')
        ledger=post['ledger'];columns=post['ledger_columns']
        require(sum(r[columns['commands'].index('effects')] for r in ledger['commands'])==2
            and all(r[columns['service_operations'].index('effects')]==0 for r in ledger['service_operations']),'S2_EXACT_MODEL_EFFECTS')
        # Both refusal rollbacks and the single commit are actual callback facts.
        events=[e for p in self.procs.values() for e in self.s.events(p)]
        for rid,outcome in zip(self.chain_requests,('after_rollback','after_commit','after_rollback')):
            require(len([e for e in events if e.get('request_id')==rid and e['event']=='s2_transaction_end' and e['outcome']==outcome])==1,'S2_EXACT_TX_OUTCOME')
        evidence=read(self.output/'TRANSACTION_EVIDENCE.json')
        require(evidence['admin_holder']['pid']==self.procs['api0'].pid
            and evidence['legacy_holder']['pid']==self.procs['api1'].pid
            and evidence['legacy_waiter'][0][0]==evidence['legacy_holder']['pg_pid'],'S2_ACTUAL_OS_PG_BINDING')
        last=next(e for e in events if e.get('request_id')==self.chain_requests[2] and e['event']=='s2_before_station')
        require(evidence['admin_waiter'][0][0]==last['pg_pid'] and len({evidence['admin_holder']['xid'],evidence['legacy_holder']['xid'],last['xid']})==3,'S2_THREE_DISTINCT_TRANSACTIONS')
