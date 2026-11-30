"""One exact recovery02 from the sealed five-session, pending-oldboot prestate."""
import os
os.environ['PYTHON_DOTENV_DISABLED']='1'
from pathlib import Path
import sys,json,hashlib,socket,subprocess,secrets,sqlite3,ctypes,shutil
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config,Denied,require
from tools.g6_business.s1_vertical import read,publish,CONTINUATION_ORIGIN as OLD
from tools.g6_business.s1_execute import helpers,config,admit_fixture,source_hashes,run,EXPECTED_HEAD
PRIOR=ROOT/'.local/pc-b1b/s1-continuation-8ea8204a83834dbc8f48e14f105f85f1'
BOOT='9f135ae7-6df3-46cf-ac25-90ff7dc55046'


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def logical_ledgers():
    result={}
    for name in ('S01.sqlite3','payment.sqlite3'):
        with sqlite3.connect((OLD/'ledgers'/name).as_uri()+'?mode=ro',uri=True) as db:
            tables=[v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name<>'sqlite_sequence' ORDER BY name")]
            result[name]={t:db.execute('SELECT * FROM "'+t+'" ORDER BY 1').fetchall() for t in tables}
    return json.loads(json.dumps(result))


def no_processes():
    command="@(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?(\\.exe)?$' -and $_.CommandLine -match 's1_vertical.py|s1_execute.py run|s1_continue.py execute|s1_recovery02.py execute' } | Select-Object ProcessId,ParentProcessId) | ConvertTo-Json"
    return json.loads(subprocess.check_output(['powershell.exe','-Command',command]).decode() or '[]')


def smoke_gate(output):
    positive=read(output/'smoke02/SMOKE_RESULT.json');negative=read(output/'smoke_privileged_negative/EXIT.json')
    require(positive['passed'] and positive['isolated']==1 and positive['dont_write_bytecode'] and positive['policy_module']=='__main__'
        and positive['database_traffic']==0 and positive['sqlite_opens']==0 and len(positive['results'])==11,'EXACT_EXECUTABLE_SMOKE')
    require(negative['exit']==1 and negative['waited'] and 'CHILD_ENV_AUTHORITY' in (output/'smoke_privileged_negative/stderr.log').read_text(),'PRIVILEGED_NEGATIVE_SMOKE')
    components=['tools/g6_business/'+n for n in ('s1_vertical.py','s1_smoke.py','s1_responses.py','native.py')]
    recorded=read(output/'SMOKE_COMPONENT_HASHES.json')
    require(recorded=={p:sha(ROOT/p) for p in components},'SMOKE_SOURCE_DRIFT')
    return dict(positive_sha256=sha(output/'smoke02/SMOKE_RESULT.json'),negative_sha256=sha(output/'smoke_privileged_negative/EXIT.json'),component_hashes=recorded)


def admit(output):
    require(not (output/'public.json').exists(),'EXCLUSIVE_ADMISSION')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==EXPECTED_HEAD,'HEAD')
    require(not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(),'INDEX')
    require(all(sha(PRIOR/p)==h for p,h in read(PRIOR/'EVIDENCE_SHA256.json')['files'].items()),'PREVIOUS_210_FILES')
    require((OLD/'CONTINUATION_ONCE_6db373d934f2.json').exists() and not (PRIOR/'RECOVERY02_ONCE_6db373d934f2.json').exists(),'NEW_ONCE_AUTHORITY')
    require(read(PRIOR/'continuation_exit.json')['exit']==1 and not (PRIOR/'race_intent.json').exists(),'NO_PREVIOUS_RACE')
    require(not no_processes(),'NO_OWNED_PROCESSES')
    smoke=smoke_gate(output);h=helpers();rows=h.inventory();previous=read(PRIOR/'docker_after.json')
    keys=('id','name','image','image_reference','mounts','networks','ports','labels','restart_policy','postgres_image_version','state','health')
    require(len(rows)==len(previous)==16,'RETAINED_COUNT')
    for b in previous:
        a=next((r for r in rows if r['id']==b['id']),None)
        require(a is not None and all(a[k]==b[k] for k in keys),'RETAINED_IDENTITY_STATE')
    publish(output/'docker_before.json',rows)
    for old in sorted(PRIOR.glob('protected_after_*.json')):
        port=int(old.stem.rsplit('_',1)[1]);target=next(r for r in rows if r['ports']=={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort=str(port))]})
        snapshot=h.snapshot(target['id']);require(snapshot==read(old),'EXACT_CHANGED_PRESTATE:'+str(port))
        publish(output/f'baseline_{port}.json',snapshot)
    d=read(PRIOR/'public.json')['config'];sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets);d.update(ports=ports,routes=[(ports[0],'GET','/health')])
    finally:
        for s in sockets:s.close()
    c=Config(**{**d,'ports':ports,'routes':tuple(tuple(x) for x in d['routes'])}).validate()
    require((c.run_id,c.schema,c.role)==('6db373d934f2','phase5_test_6db373d934f2','g6r_6db373d934f2'),'EXACT_FIXTURE')
    archive=output/'ledger_prestate_archive';archive.mkdir(exist_ok=False);provenance={}
    for p in sorted((OLD/'ledgers').iterdir()):
        if p.is_file():
            data=p.read_bytes();target=archive/p.name
            with target.open('xb') as f:f.write(data)
            provenance[str(p)]=dict(archive=str(target),sha256=hashlib.sha256(data).hexdigest())
    publish(output/'LEDGER_ARCHIVE_PROVENANCE.json',provenance)
    logical=logical_ledgers();require(logical==read(PRIOR/'LEDGER_AFTER_LOGICAL.json'),'EXACT_LEDGER_PRESTATE')
    publish(output/'LEDGER_BEFORE_LOGICAL.json',logical)
    events=logical['S01.sqlite3']['events'];require(len(events)==14 and len(logical['S01.sqlite3']['nd_journal'])==33,'LEDGER_COUNTS')
    pending=[json.loads(row[1]) for row in events if row[2]==0]
    require(len(pending)==7 and all(v['boot_id']==BOOT for v in pending) and sorted(v['seq'] for v in pending)==list(range(7)),'EXACT_PENDING_LOCAL_BATCH')
    private=read(PRIOR/'private_s1.json');private['grant_key']=secrets.token_urlsafe(36)
    publish(output/'private_s1.json',private)
    publish(output/'public.json',dict(config=d,continuation_origin=str(OLD),recovery02_origin=str(PRIOR),recovery02_pending=sorted(v['event_id'] for v in pending),process_deadline=900,review_wait=180))
    for name in ('grants','inspections'):(output/name).mkdir(exist_ok=False)
    publish(output/'REAL_FIXTURE_ADMISSION.json',admit_fixture(output))
    from tools.g6_business.s1_scope import runtime_readonly
    from psycopg import sql
    from app.seed import demo_id
    from app.config import approved_policy
    from datetime import datetime,timezone
    require(all((datetime.now(timezone.utc)-datetime.fromisoformat(v['observed_at'])).total_seconds()>approved_policy()['telemetry_stale_seconds'] for v in pending),'NATURALLY_STALE_PENDING')
    with runtime_readonly(c,private['runtime_password']) as db:
        q=lambda table,fields:db.execute(sql.SQL('SELECT '+fields+' FROM {}.{}').format(sql.Identifier(c.schema),sql.Identifier(table))).fetchall()
        sessions=q('auth_sessions','id,user_id,expires_at,revoked_at');qr=q('qr_challenges','id,expires_at,consumed_at')
        require(len(sessions)==5 and len(qr)==1 and qr[0][2] is None and qr[0][1]<datetime.now(timezone.utc),'ACTUAL_SESSION_QR_STATE')
        inbox=db.execute(sql.SQL('SELECT id,boot_id,seq,kind,observed_at,accepted,processed_at,processing_error FROM {}.device_events WHERE processed_at IS NULL AND processing_error IS NULL').format(sql.Identifier(c.schema))).fetchall()
        require(len(inbox)==1 and str(inbox[0][1])==BOOT and inbox[0][2:4]==(0,'SNAPSHOT') and str(inbox[0][0]) in {v['event_id'] for v in pending} and inbox[0][5] is False,'EXACT_PENDING_INBOX')
        require(db.execute(sql.SQL('SELECT lifecycle FROM {}.batteries WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id('S01:battery:2'),)).fetchone()==('IN_SERVICE',),'ACTIVE_PIN')
        for n in (1,2):require(db.execute(sql.SQL('SELECT service_state FROM {}.compartments WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id(f'S01:slot:{n}'),)).fetchone()==('ACTIVE',),'RESTORED_SLOT')
    class M(ctypes.Structure):_fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    m=M();m.length=ctypes.sizeof(m);require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and m.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,'RESOURCES')
    admission=dict(passed=True,fixture=c.run_id,schema=c.schema,role=c.role,sessions=sessions,qr=qr,pending_inbox=inbox,pending_event_bodies=pending,
        real_admission_sha256=sha(output/'REAL_FIXTURE_ADMISSION.json'),baseline_sha256=sha(output/'baseline_5448.json'),ledger_sha256=sha(output/'LEDGER_BEFORE_LOGICAL.json'),
        public_sha256=sha(output/'public.json'),private_sha256=sha(output/'private_s1.json'),smoke=smoke,RAM_available=m.available,disk_free=shutil.disk_usage(ROOT).free)
    publish(output/'STATE_BOUND_ADMISSION.json',admission)
    manifest=read(OLD/'S1_EXECUTION_MANIFEST.json')
    manifest.update(generation='RECOVERY02',source_hashes=source_hashes(),state_admission_sha256=sha(output/'STATE_BOUND_ADMISSION.json'),
        exact_next_operations=['legitimate TECH/CUSTOMER login; preserve old5 sessions','official Simulator restart,flush exact old7 unchanged + current-time newboot7','worker reject historical7 as EVENT_STALE_OR_FUTURE; accept current7; no ACTIVATE/RESTORE','remaining201 QR/verification/reserve/consent/mockNACK/BEGIN/readonlyreceipt','natural120s expiry; independent finalracegate; one successor race'])
    publish(output/'S1_EXECUTION_MANIFEST.json',manifest)
    print('RECOVERY02 ADMISSION PASS',flush=True)


def execute(output):
    c=config(output);approval=read(output/'CONTINUATION_REVIEW_APPROVAL.json');frozen=source_hashes()
    require(approval['verdict']=='PASS' and approval['source_hashes']==frozen and approval['fixture_runid']==c.run_id
        and approval['admission_sha256']==sha(output/'STATE_BOUND_ADMISSION.json') and approval['manifest_sha256']==sha(output/'S1_EXECUTION_MANIFEST.json'),'NEW_REVIEW_BINDING')
    require(read(output/'S1_EXECUTION_MANIFEST.json')['source_hashes']==frozen,'SOURCE_BINDING')
    admitted=read(output/'STATE_BOUND_ADMISSION.json')
    require(admitted['public_sha256']==sha(output/'public.json') and admitted['private_sha256']==sha(output/'private_s1.json'),'CONFIG_BINDING')
    smoke_gate(output);require(not no_processes_except_self(),'NO_OTHER_OWNED_PROCESSES')
    h=helpers();require(h.snapshot('doi-pin-g6-df268aa6e107-db-1')==read(output/'baseline_5448.json') and logical_ledgers()==read(output/'LEDGER_BEFORE_LOGICAL.json'),'IMMEDIATE_STATE_DRIFT')
    publish(output/'EXECUTION_ADMISSION.json',admit_fixture(output))
    publish(PRIOR/'RECOVERY02_ONCE_6db373d934f2.json',dict(output=str(output),manifest_sha256=sha(output/'S1_EXECUTION_MANIFEST.json'),source_hashes=frozen))
    publish(output/'continuation_authorization_consumed.json',approval)
    run(output,continuation=True)


def no_processes_except_self():return [r for r in no_processes() if r['ProcessId'] not in (os.getpid(),os.getppid())]


if __name__=='__main__':
    import argparse,traceback
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['admit','execute']);p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output).resolve()
    require(out.is_relative_to(ROOT/'.local') and subprocess.run(['git','check-ignore','--quiet','--',str(out)],cwd=ROOT).returncode==0,'IGNORED_OUTPUT')
    try:globals()[a.stage](out)
    except Exception as e:
        publish(out/('failure-'+a.stage+'.json'),dict(type=type(e).__name__,code=str(e) if isinstance(e,Denied) else 'REDACTED_LIBRARY_ERROR',frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(e.__traceback__)]))
        print(json.dumps(dict(stage=a.stage,status='FAILED',type=type(e).__name__)),flush=True);raise SystemExit(1)
