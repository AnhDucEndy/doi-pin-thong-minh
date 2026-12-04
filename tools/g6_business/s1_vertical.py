"""One reviewed S1 slice: actual competing successors, no general launcher.

CLI child entrypoints are pinned below. Supervisor owns provisioning and request
grants. Children receive runtime/own mock/device secrets only. Not an OS sandbox.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys
import time
from uuid import UUID,uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend'),str(ROOT/'.venv/Lib/site-packages')]
from tools.g6_business.adapter import Config,Denied,require,atomic_json
from tools.g6_business.native import database_parameters,install
from tools.g6_business.s1_scope import child_environment,body_hash


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def publish(path,value):
    path=Path(path);temporary=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
    with temporary.open('x',encoding='utf-8') as f:
        json.dump(value,f,default=str);f.flush();os.fsync(f.fileno())
    require(not path.exists(),'PUBLICATION_COLLISION');temporary.rename(path)


CONTINUATION_ORIGIN=ROOT/'.local/pc-b1b/s1-execution-05cecdef01da414199504608bd702a42'


def ledger_root(output,config):
    packet=read(Path(output)/'public.json')
    if config.profile=='laptop':
        require(packet.get('fresh_s1') is True and not any(k in packet for k in ('seeded_fixture_origin','continuation_origin')), 'NO_LAPTOP_HISTORY_ADOPTION')
        return Path(output)/'ledgers'
    if 'seeded_fixture_origin' in packet:
        origin=ROOT/'.local/pc-b1b/s1-fresh-909955d5ec3243ef89ae011e0c4a5381'
        require(Path(packet['seeded_fixture_origin']).resolve()==origin.resolve() and config.run_id=='add4db6f26ea'
            and config.schema=='phase5_test_add4db6f26ea' and config.role=='g6r_add4db6f26ea','EXACT_SEEDED_LEDGER')
        old=read(origin/'public.json')['config']
        require(all(old[k]==getattr(config,k) for k in ('run_id','schema','role','database','system_identifier')),'SEEDED_LEDGER_FIXTURE_BINDING')
        return origin/'ledgers'
    if 'continuation_origin' not in packet:return Path(output)/'ledgers'
    require(Path(packet['continuation_origin']).resolve()==CONTINUATION_ORIGIN.resolve()
        and config.run_id=='6db373d934f2' and config.schema=='phase5_test_6db373d934f2' and config.role=='g6r_6db373d934f2','EXACT_CONTINUATION_LEDGER')
    old=read(CONTINUATION_ORIGIN/'public.json')['config']
    require(all(old[k]==getattr(config,k) for k in ('run_id','schema','role','database','system_identifier')),'LEDGER_FIXTURE_BINDING')
    return CONTINUATION_ORIGIN/'ledgers'


def writable_parameters(config,password,conninfo,kwargs):
    config.validate()
    data,extra=database_parameters(config,password,conninfo,kwargs)
    # Separate injected policy ONLY in this pinned S1 child. Integration default
    # native.database_parameters remains read-only and is not modified globally.
    data['options']=data['options'].replace('default_transaction_read_only=on','default_transaction_read_only=off')
    return data,extra


def complete_inspection(sim,task,policy,output):
    """Actual child path: finish source processing before publishing stored proof."""
    from simulators.device.service import perform,flush
    op=task['context']['operation_id']
    publish(Path(output)/('source-before-inspect-'+op+'.json'),policy.eligible(sim.conn))
    outcome=perform(sim,task,technician_token='')
    require(outcome=='NO_DELIVERY_INSPECTED_READ_ONLY','READONLY_INSPECTION_RESULT')
    trailing=sim.snapshot();receipts=sim.flush()
    require(trailing['event_id'] in {v['event_id'] for v in receipts},'TRAILING_SOURCE_FLUSHED')
    sim.settle(receipts,trailing['seq'])
    publish(Path(output)/('source-before-receipt-publish-'+op+'.json'),policy.eligible(sim.conn))
    flush(sim)
    receipt=sim.conn.execute('SELECT sent FROM nd_receipts WHERE operation_id=?',(op,)).fetchone()
    disposition=sim.conn.execute('SELECT status FROM nd_receipt_dispositions WHERE operation_id=?',(op,)).fetchone()
    require(receipt is not None and receipt[0]==1 and disposition is not None and disposition[0]==202,'ACTUAL_RECEIPT_PUBLICATION_REQUIRED')
    publish(Path(output)/('receipt-published-'+op+'.json'),dict(operation_id=op,trailing_event=trailing['event_id'],sent=1,status=202))
    return outcome


class Policy:
    def __init__(self,output,config,private,record):
        self.output=Path(output);self.config=config;self.private=private;self.record=record
        import psycopg
        self.connect=psycopg.Connection.connect  # Capture before native installation.

    def query(self,statement,values=()):
        data,_=database_parameters(self.config,self.private['runtime_password'],'',dict(host='127.0.0.1',
            port=self.config.target[0],dbname=self.config.database,user=self.config.role,password=self.private['runtime_password']))
        with self.connect(**data) as c:return c.execute(statement,values).fetchall()

    def eligible(self,ledger):
        from tools.g6_business.s1_eligibility import collect
        return collect(self,ledger)

    def owned(self,table,identity):
        from psycopg import sql
        UUID(str(identity));require(table in ('batteries','compartments','swap_transactions','payments'),'OWNED_TABLE')
        rows=self.query(sql.SQL('SELECT * FROM {}.{} WHERE id=%s').format(sql.Identifier(self.config.schema),sql.Identifier(table)),(identity,))
        require(len(rows)==1,'UNOWNED_ENTITY');return rows[0]

    def actor(self,authorization):
        from psycopg import sql
        require(authorization.startswith('Bearer '),'ACTOR_HEADER')
        token_hash=hashlib.sha256(authorization[7:].encode()).hexdigest()
        q=sql.SQL('SELECT u.id,u.role,s.id FROM {}.users u JOIN {}.auth_sessions s ON s.user_id=u.id WHERE s.token_hash=%s AND u.state=\'ACTIVE\' AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()').format(*[sql.Identifier(self.config.schema)]*2)
        rows=self.query(q,(token_hash,));require(len(rows)==1,'ACTUAL_SESSION');return list(map(str,rows[0]))

    def route(self,method,path,body,authorization):
        """Only setup and BEGIN for this slice. Production rechecks all rules."""
        from app.seed import demo_id
        if method=='GET' and path=='/health':return []
        if method=='POST' and path=='/v1/auth/login':
            require(set(body)=={'username','password'} and body['username'] in self.private['passwords']
                and hmac.compare_digest(body['password'],self.private['passwords'][body['username']]),'SETUP_LOGIN')
            return []
        if path=='/v1/device/verifications' and method=='POST':
            require(set(body)=={'method','credential'} and body['method']=='QR','SETUP_VERIFICATION')
            return []  # Authenticated seed device; Backend consumes real QR row.
        actor=self.actor(authorization)
        if read(self.output/'S1_EXECUTION_MANIFEST.json').get('x05_index') in range(6,11):
            from tools.g6_business.s1_x05 import scoped_route
            matched=scoped_route(self,method,path,body,actor)
            if matched:return actor
        if method=='POST' and path=='/v1/qr-challenges':
            require(actor[1]=='CUSTOMER' and body=={'station_id':str(demo_id('S01'))},'SETUP_QR');return actor
        match=re.fullmatch(r'/v1/(batteries|compartments)/([a-f0-9-]{36})/actions',path)
        if match:
            require(method=='POST' and actor[1]=='TECHNICIAN','SETUP_ASSET_ROLE')
            allowed_ids=({str(demo_id('S01:battery:2'))} if match[1]=='batteries' else {str(demo_id('S01:slot:1')),str(demo_id('S01:slot:2'))})
            require(match[2] in allowed_ids,'SELECTED_SETUP_ENTITY')
            self.assignment(actor[0],str(demo_id('S01')))
            self.owned(match[1],match[2]);require(body.get('action')==('ACTIVATE' if match[1]=='batteries' else 'RESTORE'),'SETUP_ASSET_ACTION')
            return actor
        match=re.fullmatch(r'/v1/swaps/([a-f0-9-]{36})(/reserve|/consent|/recovery|/recovery/evidence)?',path)
        require(match is not None,'S1_ROUTE');swap=match[1];self.owned('swap_transactions',swap);suffix=match[2]
        if suffix in ('/reserve','/consent'):
            require(method=='POST' and actor[1]=='CUSTOMER','SETUP_SWAP_ROLE')
            from psycopg import sql
            require(self.query(sql.SQL('SELECT customer_id FROM {}.swap_transactions WHERE id=%s').format(sql.Identifier(self.config.schema)),(swap,))[0][0]==UUID(actor[0]),'SWAP_OWNER')
        elif suffix=='/recovery' and method=='GET':
            require(actor[1]=='TECHNICIAN','RECOVERY_ROLE');self.assignment(actor[0],str(demo_id('S01')))
        elif suffix=='/recovery/evidence' and method=='POST':
            from app.api.no_delivery_schemas import P8NDBeginRequest
            P8NDBeginRequest.model_validate(body);require(actor[1]=='TECHNICIAN','BEGIN_ROLE')
            # Exact actual session/assignment/entity scope, checked on each grant.
            from tools.g6_business.s1_scope import RequestBinding,admit_request
            data,_=database_parameters(self.config,self.private['runtime_password'],'',dict(host='127.0.0.1',port=self.config.target[0],dbname=self.config.database,user=self.config.role,password=self.private['runtime_password']))
            from psycopg import sql
            station=str(self.query(sql.SQL('SELECT station_id FROM {}.swap_transactions WHERE id=%s').format(sql.Identifier(self.config.schema)),(swap,))[0][0])
            with self.connect(**data) as c:admit_request(self.config,c,RequestBinding(method,path,'BEGIN_OPERATION',body_hash(body),actor[0],actor[2],swap,station),body)
        else:require(False,'SLICE_ACTION')
        return actor

    def assignment(self,actor,station):
        from psycopg import sql
        require(bool(self.query(sql.SQL('SELECT 1 FROM {}.user_station_assignments WHERE user_id=%s AND station_id=%s').format(sql.Identifier(self.config.schema)),(actor,station))),'CURRENT_SETUP_ASSIGNMENT')

    def grant(self,method,path,body,headers):
        if path=='/v1/device/verifications':
            require(hmac.compare_digest(headers.get('X-Device-Key',''),self.private['device_keys']['S01']),'SETUP_DEVICE')
        actor=self.route(method,path,body,headers.get('Authorization',''))
        identity=uuid4().hex
        packet=dict(method=method,path=path,body_hash=body_hash(body),auth_hash=hashlib.sha256(headers.get('Authorization','').encode()).hexdigest(),
                    idem_hash=hashlib.sha256(headers.get('Idempotency-Key','').encode()).hexdigest(),actor=actor)
        packet['signature']=hmac.new(self.private['grant_key'].encode(),json.dumps(packet,sort_keys=True).encode(),'sha256').hexdigest()
        publish(self.output/'grants'/(identity+'.json'),packet)
        return identity

    def incoming(self,method,path,query,body,headers):
        if method=='GET' and path=='/health' and not query:return []
        if path in ('/v1/device/events','/v1/device/recovery-observations','/v1/device/commands','/v1/device/recovery-tasks'):
            require(hmac.compare_digest(headers.get('x-device-key',''),self.private['device_keys']['S01']),'DEVICE_BINDING')
            require((method,path) in (('POST','/v1/device/events'),('POST','/v1/device/recovery-observations'),('GET','/v1/device/commands'),('GET','/v1/device/recovery-tasks')),'DEVICE_METHOD')
            require(query==('limit=100' if path=='/v1/device/commands' else ''),'DEVICE_QUERY')
            if path.endswith('recovery-observations'):require(body.get('protocol_version')=='0.3','NO_PHYSICAL_SERVICE_RECEIPT')
            return ['DEVICE_S01']
        require(not query,'NO_QUERY')
        identity=headers.get('x-s1-request-id','');require(bool(re.fullmatch('[a-f0-9]{32}',identity)),'REQUEST_GRANT')
        packet=read(self.output/'grants'/(identity+'.json'));signature=packet.pop('signature')
        require(hmac.compare_digest(signature,hmac.new(self.private['grant_key'].encode(),json.dumps(packet,sort_keys=True).encode(),'sha256').hexdigest()),'GRANT_SIGNATURE')
        require(packet['method']==method and packet['path']==path and packet['body_hash']==body_hash(body)
            and packet['auth_hash']==hashlib.sha256(headers.get('authorization','').encode()).hexdigest()
            and packet['idem_hash']==hashlib.sha256(headers.get('idempotency-key','').encode()).hexdigest(),'GRANT_BINDING')
        # A race's second request may wait while the winner is uncommitted. Do
        # not replace Backend expected-version handling with a synthetic gate.
        self.route(method,path,body,headers.get('authorization',''))
        return packet['actor']

    def http(self,request):
        u=request.url;require(u.scheme=='http' and u.host=='127.0.0.1' and not u.userinfo,'S1_LITERAL_LOOPBACK')
        require(u.raw_path.decode('ascii').split('?')[0]==u.path,'ENCODED_PATH')
        require(u.port in self.config.ports,'OWNED_HTTP_PORT')
        mock=self.config.ports[2]
        body=json.loads(request.content) if request.content else {}
        if u.port==mock:
            require(not u.query and hmac.compare_digest(request.headers.get('x-service-key',''),self.private['payment_key']),'MOCK_AUTH')
            if request.method=='POST' and u.path=='/mock/v1/charges':
                from app.api.payments import ProviderChargeRequest
                from psycopg import sql
                parsed=ProviderChargeRequest.model_validate(body)
                rows=self.query(sql.SQL('SELECT provider_key,swap_id,amount_minor,currency FROM {}.payments WHERE id=%s').format(sql.Identifier(self.config.schema)),(parsed.payment_id,))
                require(rows==[(parsed.provider_key,parsed.swap_id,parsed.amount_minor,parsed.currency)],'EXACT_OWNED_CHARGE')
            else:
                require(request.method=='GET' and re.fullmatch(r'/mock/v1/charges/[a-f0-9-]{36}',u.path),'MOCK_CHARGE_ONLY')
                from psycopg import sql
                require(bool(self.query(sql.SQL('SELECT 1 FROM {}.payments WHERE provider_key=%s').format(sql.Identifier(self.config.schema)),(u.path.rsplit('/',1)[1],))),'OWNED_CHARGE_KEY')
            return
        self.incoming(request.method,u.path,u.query.decode(),body,request.headers)

    def response(self,request,response):
        from tools.g6_business.s1_responses import transport_response
        value=transport_response(request,response)
        if request.url.port==self.config.ports[2] and value.get('result')!='NOT_FOUND':
            from psycopg import sql
            rows=self.query(sql.SQL('SELECT amount_minor,currency FROM {}.payments WHERE provider_key=%s').format(sql.Identifier(self.config.schema)),(value['provider_key'],))
            require(rows==[(value['amount_minor'],value['currency'])],'EXACT_MOCK_RESPONSE_MONEY')


def pending_source_pause(output):
    return next((p for p in sorted(Path(output).glob('source-pause-*.json')) if re.fullmatch(r'source-pause-\d{3}',p.stem) and not (Path(output)/(p.stem+'-resume.json')).exists()),None)


def child(output,kind):
    from dataclasses import asdict
    output=Path(output).resolve();require(output.is_relative_to(ROOT/'.local'),'OUTPUT')
    if kind=='response_smoke':
        from tools.g6_business.s1_smoke import run
        return run(output,Policy)
    if kind=='publication_smoke':
        from tools.g6_business.s1_publication_smoke import run
        return run(output,complete_inspection)
    require(kind in ('api0','api1','mock','device_worker','payment_worker','sim','write_probe'),'CHILD_KIND')
    packet=read(output/'public.json');d=packet['config'];config=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(x) for x in d['routes'])}).validate()
    private=read(output/'private_s1.json');directory=output/('child-'+kind);directory.mkdir(exist_ok=False)
    ledgers=ledger_root(output,config)
    seq=0
    import threading
    record_lock=threading.Lock()
    def record(value):
        nonlocal seq
        with record_lock:
            require(value.get('pid',os.getpid())==os.getpid(),'RECORD_PID')
            seq+=1;atomic_json(directory/f'event-{seq:05d}.json',{**value,'pid':os.getpid(),'parent_pid':os.getppid(),'monotonic':time.monotonic()})
    require(not any(k in os.environ for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL','PGPASSWORD','HTTP_PROXY','HTTPS_PROXY')),'CHILD_ENV_AUTHORITY')
    record(dict(event='enter',kind=kind,environment_keys=sorted(os.environ),executable=sys.executable))
    os.environ.update(PYTHON_DOTENV_DISABLED='1',DATABASE_SCHEMA=config.schema,
        DATABASE_URL=f'postgresql+psycopg://{config.role}:{private["runtime_password"]}@127.0.0.1:{config.target[0]}/{config.database}',
        PAYMENT_MOCK_URL='http://127.0.0.1:'+str(config.ports[2]),PAYMENT_LEDGER_PATH=str(ledgers/'payment.sqlite3'),
        PAYMENT_SERVICE_KEY=private['payment_key'],PAYMENT_CALLBACK_KEY=private['callback_key'],DEVICE_KEY_DERIVATION_SECRET=private['device_secret'])
    policy=Policy(output,config,private,record)
    def sqlite_bound(path):
        require(not str(path).startswith('file:') and Path(path).resolve() in {(ledgers/'S01.sqlite3').resolve(),(ledgers/'payment.sqlite3').resolve()},'EXACT_AUTHORITATIVE_LEDGER')
    install(config,private['runtime_password'],output,record,connect_policy=writable_parameters,http_policy=policy.http,
            sqlite_policy=sqlite_bound,http_response_policy=policy.response)
    deadline=time.monotonic()+900  # Process budget only; business TTL stays120s.
    def running():
        require(time.monotonic()<deadline,'CHILD_DEADLINE')
        if (directory/'stop.json').exists():
            require(read(directory/'stop.json')=={'pid':os.getpid()},'OWNED_STOP');return False
        return True
    if kind.startswith('api') or kind=='mock':
        import uvicorn
        from app.main import create_app
        from app.application import no_delivery
        from sqlalchemy import text
        if kind=='mock':
            from simulators.payment.main import create_app as mock_app
            app=mock_app(path=ledgers/'payment.sqlite3')
        else:app=create_app()
        original=no_delivery.audit
        def audit(session,db,actor,case,action,*a,**kw):
            original(session,db,actor,case,action,*a,**kw)
            if kind=='api0' and action=='ND_SUCCESSOR_LINKED' and packet.get('x05_index') is None:
                data=dict(event='successor_barrier',pid=os.getpid(),pg_pid=session.scalar(text('select pg_backend_pid()')),
                    transaction=session.scalar(text('select txid_current()')),request_id=request_scope.get(),case_version=case['version'])
                publish(output/'barrier.json',data);record(data)
                end=time.monotonic()+3
                while not (output/'release.json').exists():
                    require(time.monotonic()<end,'BARRIER_TIMEOUT');time.sleep(.015)
        import contextvars
        request_scope=contextvars.ContextVar('s1_request',default=None)
        original_record=no_delivery.record
        def trace_record(request,session,*a,**kw):
            record(dict(event='request_transaction',request_id=request_scope.get(),
                pg_pid=session.scalar(text('select pg_backend_pid()')),transaction=session.scalar(text('select txid_current()'))))
            return original_record(request,session,*a,**kw)
        no_delivery.record=trace_record
        no_delivery.audit=audit
        if read(output/'S1_EXECUTION_MANIFEST.json').get('x05_index') in range(6,11):
            from tools.g6_business.s1_x05 import install_hooks
            install_hooks(output,kind,record,request_scope)
        @app.middleware('http')
        async def gate(request,call_next):
            raw=await request.body();body=json.loads(raw) if raw else {}
            try:
                if kind=='mock':
                    import httpx
                    policy.http(httpx.Request(request.method,str(request.url),headers=request.headers,content=raw));actor=['MOCK_ONLY']
                else:actor=policy.incoming(request.method,request.url.path,request.url.query,body,request.headers)
            except Denied as e:
                from fastapi.responses import JSONResponse
                record(dict(event='incoming_denied',code=str(e)));return JSONResponse(status_code=403,content={'code':'S1_SCOPE_DENIED'})
            rid=request.headers.get('x-s1-request-id');token=request_scope.set(rid)
            try:
                record(dict(event='request_enter',request_id=rid,method=request.method,path=request.url.path,body_hash=body_hash(body),actor=actor))
                response=await call_next(request)
                record(dict(event='request_exit',request_id=rid,status=response.status_code));return response
            finally:request_scope.reset(token)
        class Server(uvicorn.Server):
            async def startup(self,sockets=None):
                await super().startup(sockets)
                if self.started:record(dict(event='ready',port=config.ports[2 if kind=='mock' else int(kind[-1])]))
            async def on_tick(self,counter):
                if not running():self.should_exit=True
                return await super().on_tick(counter)
        server=Server(uvicorn.Config(app,host='127.0.0.1',port=config.ports[2 if kind=='mock' else int(kind[-1])],loop='asyncio',access_log=False,log_level='warning',timeout_graceful_shutdown=4));server.run();require(server.started,'API_START')
    elif kind in ('device_worker','payment_worker','write_probe'):
        from app.config import Settings,approved_policy
        from app.infrastructure.db import Database
        from sqlalchemy import text
        db=Database(Settings.from_env())
        try:
            if kind=='write_probe':
                with db.sessions() as s:require(s.scalar(text('show transaction_read_only'))=='off','S1_WRITABLE_NATIVE')
                record(dict(event='writable_native_verified'))
                import psycopg,httpx,socket
                params=dict(host='127.0.0.1',port=config.target[0],dbname=config.database,user=config.role,password=private['runtime_password'])
                for role in ('postgres','doi_pin_migrator','doi_pin_runtime'):
                    try:psycopg.connect(**{**params,'user':role})
                    except Denied:record(dict(event='wrong_role_denied_before_traffic',role=role))
                    else:require(False,'ROLE_CONTROL')
                for port in range(5432,5450):
                    try:psycopg.connect(**{**params,'port':port,'dbname':'protected'})
                    except Denied:record(dict(event='protected_native_denied',port=port))
                    else:require(False,'NATIVE_CONTROL')
                from tools.g6_business.s1_foreign_probe import load as load_foreign, prove
                targets, foreign = load_foreign(output, config)
                prove(config, lambda: psycopg.connect(**params), targets, foreign['targets'], record)
                for statement in ('CREATE TABLE '+config.schema+'.forbidden_canary(i integer)',
                    'UPDATE '+config.schema+'.audit_events SET action=action WHERE false',
                    'DELETE FROM '+config.schema+'.audit_events WHERE false','SET ROLE doi_pin_migrator'):
                    with psycopg.connect(**params) as c:
                        try:c.execute(statement)
                        except psycopg.errors.InsufficientPrivilege:record(dict(event='owned_forbidden_write_denied',sqlstate='42501',statement_hash=hashlib.sha256(statement.encode()).hexdigest()));c.rollback()
                        else:c.rollback();require(False,'FORBIDDEN_WRITE_CONTROL')
                for address in [('127.0.0.1',5433),('127.0.0.1',config.ports[0]),('::1',config.ports[0]),('example.com',443)]:
                    try:
                        with socket.socket() as s:s.connect(address)
                    except Denied:record(dict(event='raw_denied',address=address))
                    else:require(False,'RAW_CONTROL')
                with httpx.Client(trust_env=False,follow_redirects=False) as h:
                    for port,path in [(5433,'/health'),(config.ports[2],'/mock/v1/refunds'),(config.ports[0],'/v1/payments/'+str(uuid4())+'/refund')]:
                        try:h.post('http://127.0.0.1:'+str(port)+path,json={})
                        except Denied:record(dict(event='HTTP_denied_before_traffic',port=port,path=path))
                        else:require(False,'HTTP_CONTROL')
            else:
                record(dict(event='ready'))
                while running():
                    if (output/'pause_workers_after.json').exists():
                        if not (output/(kind+'_handover_paused.json')).exists():publish(output/(kind+'_handover_paused.json'),dict(pid=os.getpid()))
                        time.sleep(.04);continue
                    if (output/'pause_workers.json').exists() and not (output/'resume_workers.json').exists():
                        if not (output/(kind+'_paused.json')).exists():publish(output/(kind+'_paused.json'),dict(pid=os.getpid()))
                        time.sleep(.04);continue
                    if kind=='device_worker':
                        from app.workers.device import tick
                        tick(db,approved_policy())
                    else:
                        from app.workers.payment import tick
                        tick(db)
                    time.sleep(.2)
        finally:db.engine.dispose()
    else:
        from simulators.device.main import Simulator
        from simulators.device.service import perform,flush
        sim=Simulator('S01',private['device_keys']['S01'],'http://127.0.0.1:'+str(config.ports[0]),ledgers/'S01.sqlite3',scenario='nack')
        if kind=='sim':
            original_settle=sim.settle;first_batch=('continuation_origin' in packet or packet.get('fresh_s1') is True);resumed_batch=False
            def staged_settle(receipts,min_seq=0):
                nonlocal first_batch,resumed_batch
                gate=None
                if first_batch:first_batch=False;gate='first'
                elif (output/'resume_sim.json').exists() and not resumed_batch:resumed_batch=True;gate='handover'
                if gate:
                    publish(output/(gate+'_batch_queued.json'),dict(pid=os.getpid(),boot_id=sim.boot,event_ids=[v['event_id'] for v in receipts]))
                    until=time.monotonic()+25
                    while not (output/('allow_'+gate+'_settle.json')).exists():
                        require(time.monotonic()<until and running(),'FIRST_BATCH_GATE_TIMEOUT');time.sleep(.04)
                return original_settle(receipts,min_seq)
            sim.settle=staged_settle
        done=set();record(dict(event='ready',boot_id=sim.boot))
        try:
            while running():
                pending=pending_source_pause(output)
                if pending is not None:
                    ack=output/(pending.stem+'-ack.json')
                    if not ack.exists():publish(ack,dict(pid=os.getpid(),boot=sim.boot,seq=sim.seq))
                    time.sleep(.025);continue
                if (output/'pause_after_handover.json').exists():
                    if not (output/'sim_handover_paused.json').exists():publish(output/'sim_handover_paused.json',dict(pid=os.getpid(),boot=sim.boot))
                    time.sleep(.04);continue
                if (output/'pause_sim.json').exists() and not (output/'resume_sim.json').exists():
                    if not (output/'sim_paused.json').exists():publish(output/'sim_paused.json',dict(pid=os.getpid(),boot=sim.boot))
                    time.sleep(.04);continue
                sim.cycle()
                for path in sorted((output/'inspections').glob('*.json')):
                    op=read(path)['operation_id']
                    if op in done:continue
                    tasks=sim.http.get('/v1/device/recovery-tasks');tasks.raise_for_status()
                    task=next((t for t in tasks.json()['items'] if t.get('context',{}).get('operation_id')==op),None)
                    require(task is not None,'INSPECTION_TASK')
                    if packet.get('fresh_s1'):complete_inspection(sim,task,policy,output)
                    else:
                        outcome=perform(sim,task,technician_token='')
                        require(outcome=='NO_DELIVERY_INSPECTED_READ_ONLY','READONLY_INSPECTION_RESULT')
                        sim.snapshot();receipts=sim.flush();sim.settle(receipts);flush(sim)
                    done.add(op);record(dict(event='inspection',operation_id=op,boot=sim.boot))
                end=time.monotonic()+5
                while running() and time.monotonic()<end:
                    if pending_source_pause(output) is not None:break
                    time.sleep(.05)
        finally:sim.close()
    record(dict(event='completed',kind=kind,exit_code=0))


if __name__=='__main__':
    try:child(sys.argv[1],sys.argv[2])
    except Exception as e:
        import traceback
        print(json.dumps(dict(error_type=type(e).__name__,code=str(e) if isinstance(e,Denied) else 'REDACTED',frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(e.__traceback__)])),file=sys.stderr);sys.exit(1)
