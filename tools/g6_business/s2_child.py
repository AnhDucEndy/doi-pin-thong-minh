"""Pinned finite X06 child, reusing native restrictions and official services."""
from pathlib import Path
import os,sys,json,time,threading,hashlib
from datetime import datetime,timezone
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend'),str(ROOT/'.venv/Lib/site-packages')]
from tools.g6_business.adapter import require,atomic_json,Denied
from tools.g6_business.s2_profile import Profile,source_hashes
from tools.g6_business.s1_vertical import read,publish,writable_parameters,pending_source_pause
from tools.g6_business.native import install
from tools.g6_business.s1_scope import body_hash
from tools.g6_business.s2_x06 import Policy,install_hooks


def child(output,kind):
    p=Profile.load(output);p.validate_consumed();output=p.output;config=p.config
    require(p.manifest['index']==1,'S2_CHILD_SCENARIO')
    intent=read(output/'setup_intent.json')
    require(intent['supervisor_pid']==os.getppid() and intent['fixture']==config.run_id
        and intent['source_hashes']==source_hashes(),'S2_PARENT_SETUP_BINDING')
    require(kind in ('api0','api1','mock','device_worker','payment_worker','sim','write_probe'),'S2_CHILD_KIND')
    private=read(output/'private_s1.json');ledgers=output/'ledgers';directory=output/('child-'+kind);directory.mkdir(exist_ok=False)
    seq=0;lock=threading.Lock()
    def record(value):
        nonlocal seq
        with lock:
            require(value.get('pid',os.getpid())==os.getpid(),'S2_RECORD_PID');seq+=1
            atomic_json(directory/f'event-{seq:05d}.json',{**value,'pid':os.getpid(),
                'parent_pid':os.getppid(),'monotonic':time.monotonic()})
    require(not any(k in os.environ for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL','PGPASSWORD','HTTP_PROXY','HTTPS_PROXY')),'S2_CHILD_PRIVILEGED_ENV')
    record(dict(event='enter',kind=kind,executable=sys.executable,environment_keys=sorted(os.environ)))
    os.environ.update(PYTHON_DOTENV_DISABLED='1',DATABASE_SCHEMA=config.schema,
        DATABASE_URL=f'postgresql+psycopg://{config.role}:{private["runtime_password"]}@127.0.0.1:5449/{config.database}',
        PAYMENT_MOCK_URL='http://127.0.0.1:'+str(config.ports[2]),PAYMENT_LEDGER_PATH=str(ledgers/'payment.sqlite3'),
        PAYMENT_SERVICE_KEY=private['payment_key'],PAYMENT_CALLBACK_KEY=private['callback_key'],DEVICE_KEY_DERIVATION_SECRET=private['device_secret'])
    policy=Policy(output,config,private,record)
    def sqlite_bound(path):
        require(not str(path).startswith('file:') and Path(path).resolve() in
            {(ledgers/'S01.sqlite3').resolve(),(ledgers/'payment.sqlite3').resolve()},'S2_OWNED_LEDGER')
    install(config,private['runtime_password'],output,record,connect_policy=writable_parameters,
        http_policy=policy.http,sqlite_policy=sqlite_bound,http_response_policy=policy.response)
    end=time.monotonic()+900
    def running():
        require(time.monotonic()<end,'S2_CHILD_PROCESS_DEADLINE')
        if (directory/'stop.json').exists():
            require(read(directory/'stop.json')=={'pid':os.getpid()},'S2_OWNED_STOP');return False
        return True
    if kind.startswith('api') or kind=='mock':
        import uvicorn,contextvars
        if kind=='mock':
            from simulators.payment.main import create_app
            app=create_app(path=ledgers/'payment.sqlite3')
        else:
            from app.main import create_app
            app=create_app()
        scope=contextvars.ContextVar('s2_request',default=None)
        if kind!='mock':install_hooks(output,kind,record,scope)
        @app.middleware('http')
        async def gate(request,call_next):
            raw=await request.body();body=json.loads(raw) if raw else {}
            try:
                if kind=='mock':
                    import httpx
                    policy.http(httpx.Request(request.method,str(request.url),headers=request.headers,content=raw));actor=['MOCK_CHARGE_ONLY']
                else:actor=policy.incoming(request.method,request.url.path,request.url.query,body,request.headers)
            except Denied as error:
                from fastapi.responses import JSONResponse
                record(dict(event='incoming_denied',code=str(error)));return JSONResponse(status_code=403,content={'code':'S2_SCOPE_DENIED'})
            rid=request.headers.get('x-s1-request-id');token=scope.set(rid)
            try:
                record(dict(event='request_enter',request_id=rid,method=request.method,path=request.url.path,body_hash=body_hash(body),actor=actor))
                response=await call_next(request)
                record(dict(event='request_exit',request_id=rid,status=response.status_code));return response
            finally:scope.reset(token)
        class Server(uvicorn.Server):
            async def startup(self,sockets=None):
                await super().startup(sockets)
                if self.started:record(dict(event='ready'))
            async def on_tick(self,counter):
                if not running():self.should_exit=True
                return await super().on_tick(counter)
        server=Server(uvicorn.Config(app,host='127.0.0.1',port=config.ports[2 if kind=='mock' else int(kind[-1])],
            loop='asyncio',access_log=False,log_level='warning',timeout_graceful_shutdown=4))
        server.run();require(server.started,'S2_SERVER_STARTED')
    elif kind in ('device_worker','payment_worker','write_probe'):
        from app.infrastructure.db import Database
        from app.config import Settings,approved_policy
        db=Database(Settings.from_env())
        try:
            if kind=='write_probe':
                import psycopg,socket
                from tools.g6_business.native import database_parameters
                params,_=database_parameters(config,private['runtime_password'],'',dict(host='127.0.0.1',port=5449,dbname=config.database,user=config.role,password=private['runtime_password']))
                for statement in ('UPDATE '+config.schema+'.audit_events SET action=action WHERE false',
                    'DELETE FROM '+config.schema+'.audit_events WHERE false','SET ROLE doi_pin_migrator'):
                    with psycopg.connect(**params) as connection:
                        try:connection.execute(statement)
                        except psycopg.errors.InsufficientPrivilege:
                            connection.rollback();record(dict(event='owned_forbidden_write_denied',statement_hash=hashlib.sha256(statement.encode()).hexdigest(),sqlstate='42501'))
                        else:connection.rollback();require(False,'S2_RUNTIME_WRITE_GUARD')
                record(dict(event='ready'))
            else:
                record(dict(event='ready'))
                while running():
                    if (output/'pause_workers.json').exists() and not (output/'resume_workers.json').exists():
                        if not (output/(kind+'_paused.json')).exists():publish(output/(kind+'_paused.json'),dict(pid=os.getpid()))
                        time.sleep(.025);continue
                    if kind=='device_worker':
                        from app.workers.device import tick
                        tick(db,approved_policy())
                    else:
                        from app.workers.payment import tick
                        tick(db)
                    time.sleep(.15)
        finally:db.engine.dispose()
    else:
        from simulators.device.main import Simulator
        from simulators.device.service import perform,flush as service_flush
        sim=Simulator('S01',private['device_keys']['S01'],'http://127.0.0.1:'+str(config.ports[0]),ledgers/'S01.sqlite3',scenario='physical')
        original_flush=sim.flush;original_settle=sim.settle
        def flush():
            receipts=[];late=[];command_id=None
            for row in sim.conn.execute('SELECT * FROM events WHERE sent=0 ORDER BY rowid').fetchall():
                body=json.loads(row['body'])
                if body['kind'] in ('DOOR','PRESENCE') and body.get('command_id'):
                    command=sim.conn.execute('SELECT body FROM commands WHERE id=?',(body['command_id'],)).fetchone()
                    if command and json.loads(command['body'])['kind']=='OPEN_SUPPLY':
                        late.append(row['id']);command_id=body['command_id']
                        if not (output/'release-late-events.json').exists():continue
                response=sim.http.post('/v1/device/events',json=body);require(response.status_code==202,'S2_EVENT_HTTP')
                sim.conn.execute('UPDATE events SET sent=1,receipt=? WHERE id=?',(json.dumps(response.json()),row['id']));sim.conn.commit()
                receipts.append(response.json())
            if late and not (output/'LATE_PICKUP_EVENTS.json').exists():
                require(len(late)==3,'S2_WITHHELD_EXACT_THREE');publish(output/'LATE_PICKUP_EVENTS.json',dict(ids=late,command_id=command_id))
            return receipts
        sim.flush=flush
        first=True
        def settle(receipts,min_seq=0):
            nonlocal first
            if first:
                first=False
                publish(output/'first_batch_queued.json',dict(pid=os.getpid(),boot_id=sim.boot,event_ids=[r['event_id'] for r in receipts]))
                limit=time.monotonic()+25
                while not (output/'allow_first_settle.json').exists():
                    require(running() and time.monotonic()<limit,'S2_FIRST_BATCH_TIMEOUT');time.sleep(.025)
            return original_settle(receipts,min_seq)
        sim.settle=settle;done=set();record(dict(event='ready',boot_id=sim.boot))
        try:
            while running():
                pause=pending_source_pause(output)
                if pause:
                    if not (output/(pause.stem+'-ack.json')).exists():publish(output/(pause.stem+'-ack.json'),dict(pid=os.getpid(),boot=sim.boot,seq=sim.seq))
                    time.sleep(.025);continue
                sim.cycle()
                if (output/'release-late-events.json').exists() and not (output/'LATE_EVENTS_DELIVERED.json').exists():
                    late=read(output/'LATE_PICKUP_EVENTS.json')
                    rows=[sim.conn.execute('SELECT receipt FROM events WHERE id=?',(i,)).fetchone() for i in late['ids']]
                    require(all(json.loads(r[0])['processing_state']=='REJECTED' for r in rows),'S2_LATE_DISPOSITIONS')
                    publish(output/'LATE_EVENTS_DELIVERED.json',dict(ids=late['ids'],original_timestamps_preserved=True))
                for path in sorted((output/'inspections').glob('*.json')):
                    op=read(path)['operation_id']
                    if op in done:continue
                    tasks=sim.http.get('/v1/device/recovery-tasks');tasks.raise_for_status()
                    task=next((t for t in tasks.json()['items'] if t.get('operation_id')==op),None)
                    require(task is not None and task['purpose']=='VERIFY_NEW_DELIVERY','S2_LEGACY_TASK')
                    actor=read(output/'service-actor.json')['authorization'].removeprefix('Bearer ')
                    outcome=perform(sim,task,technician_token=actor);require(outcome=='OBSERVED','S2_REAL_POSSESSION')
                    trailing=sim.snapshot();receipts=sim.flush();sim.settle(receipts,trailing['seq']);service_flush(sim)
                    row=sim.conn.execute('SELECT sent,effects FROM service_operations WHERE id=?',(op,)).fetchone()
                    require(row and row[0]==1 and row[1]==0,'S2_READONLY_RECEIPT_STORED')
                    publish(output/('receipt-published-'+op+'.json'),dict(operation_id=op,outcome=outcome,service_effects=0,trailing_event=trailing['event_id']))
                    done.add(op)
                limit=time.monotonic()+3
                while running() and time.monotonic()<limit:
                    if pending_source_pause(output):break
                    time.sleep(.025)
        finally:sim.close()
    record(dict(event='completed',kind=kind,exit_code=0))


if __name__=='__main__':
    try:child(sys.argv[1],sys.argv[2])
    except BaseException as error:
        from tools.g6_business.s1_failure import failure_report,exception_info
        failure_report(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'.local',
            'S2_CHILD_FAILURE-'+(sys.argv[2] if len(sys.argv)>2 else 'unknown'),exception_info(error))
        raise
