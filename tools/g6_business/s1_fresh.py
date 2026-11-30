"""One approved fresh S1 fixture, on retained PC5448 only. No general resume."""
import os
os.environ['PYTHON_DOTENV_DISABLED']='1'
from pathlib import Path
import sys,json,hashlib,subprocess,socket,secrets,ctypes,shutil
from dataclasses import asdict
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config,Denied,require
from tools.g6_business.s1_execute import helpers,source_hashes,config,authority,admit_fixture,run,EXPECTED_HEAD,TARGET
from tools.g6_business.s1_vertical import read,publish,CONTINUATION_ORIGIN as OLD
from tools.g6_business.s1_recovery02 import PRIOR as RECOVERY01
from tools.g6_business.s1_review_envelope import ENVELOPE
PRIOR=ROOT/'.local/pc-b1b/s1-recovery02-8ecad6bdc1664c44b52611037ca65bc4'
ALLOCATION_ONCE=ROOT/'.local/pc-b1b/s1-fresh-d22651f2-allocation.once.json'


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def git_gate(output):
    b=read(output/'SOURCE_BEFORE.json')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==EXPECTED_HEAD==b['head'],'HEAD')
    require(subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).decode().strip()==b['branch'],'BRANCH')
    require(sha(ROOT/'.git/index')==b['index'] and not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(),'INDEX')
    require(sha(ROOT/'.env')==b['env'] and sha(ROOT/'docs/PHASE8A_NFR06_AUDIT_COVERAGE.json')==b['audit'],'PRIVATE_INCIDENTAL_PRESERVATION')


def no_owned():
    command="ConvertTo-Json -InputObject @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?(\\.exe)?$' -and $_.CommandLine -match 's1_vertical.py|s1_execute.py run|s1_continue.py execute|s1_recovery02.py execute|s1_fresh.py execute' } | Select-Object ProcessId,ParentProcessId)"
    rows=json.loads(subprocess.check_output(['powershell.exe','-Command',command]).decode())
    return [r for r in rows if r['ProcessId'] not in (os.getpid(),os.getppid())]


def plan(output):
    git_gate(output);require(not no_owned(),'NO_ACTIVE_S1')
    require(not (output/'public.json').exists(),'EXCLUSIVE_FRESH_PLAN')
    require(not ALLOCATION_ONCE.exists(),'ONE_ADDITIONAL_FIXTURE')
    require(all(sha(PRIOR/p)==h for p,h in read(PRIOR/'EVIDENCE_SHA256.json')['files'].items()),'PRIOR566_PRESERVED')
    h=helpers();inventory=h.inventory();prior=read(PRIOR/'docker_after.json')
    keys=('id','name','image','image_reference','mounts','networks','ports','labels','restart_policy','postgres_image_version','state','health')
    require(len(inventory)==len(prior)==16,'RETAINED_COUNT')
    for b in prior:
        a=next((r for r in inventory if r['id']==b['id']),None)
        require(a is not None and all(a[k]==b[k] for k in keys),'RETAINED_IDENTITY_STATE')
    publish(output/'docker_before.json',inventory)
    for path in sorted(PRIOR.glob('protected_after_*.json')):
        port=int(path.stem.rsplit('_',1)[1]);row=next(r for r in inventory if r['ports']=={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort=str(port))]})
        snapshot=h.snapshot(row['id']);require(snapshot==read(path),'PROTECTED_READONLY_BASELINE:'+str(port));publish(output/f'baseline_{port}.json',snapshot)
    # Negative probe uses the actual new admission, only readonly native/SQLite.
    from tools.g6_business.s1_runner import Policy
    import sqlite3
    oldc=config(PRIOR);oldp=Policy(PRIOR,oldc,read(PRIOR/'private_s1.json'),lambda e:None)
    archive=output/'blocked_ledger_archive';archive.mkdir(exist_ok=False);hashes={}
    for p in sorted((OLD/'ledgers').iterdir()):
        if p.is_file():
            data=p.read_bytes()
            with (archive/p.name).open('xb') as f:f.write(data)
            hashes[str(p)]=hashlib.sha256(data).hexdigest()
    publish(output/'BLOCKED_LEDGER_ARCHIVE_HASHES.json',hashes)
    try:
        with sqlite3.connect((OLD/'ledgers/S01.sqlite3').as_uri()+'?mode=ro',uri=True) as ledger:oldp.eligible(ledger)
    except Denied as error:
        require(str(error)=='SOURCE_NOT_ACCEPTED_PROCESSED','EXACT_BLOCKED_REFUSAL')
        publish(output/'BLOCKED_SOURCE_REFUSAL.json',dict(passed=True,code=str(error),read_only=True,business_requests=0,charge_before=1,charge_after=1))
    else:require(False,'BLOCKED_HISTORY_FALSE_POSITIVE')
    require(h.snapshot(TARGET)==read(output/'baseline_5448.json'),'BLOCKED_PROBE_NO_DB_MUTATION')
    sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets)
        rid=uuid4().hex[:12];c=Config(rid,'phase5_test_'+rid,'g6r_'+rid,'doi_pin_g6_df268aa6e107','7712160968488140838',ports,((ports[0],'GET','/health'),),profile='pc').validate()
    finally:
        for s in sockets:s.close()
    _,admin=authority(c)
    import psycopg
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000 -clock_timeout=5000') as db:
        require(not db.execute('SELECT 1 FROM pg_namespace WHERE nspname=%s',(c.schema,)).fetchall() and not db.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(c.role,)).fetchall(),'FRESH_COLLISION')
    class M(ctypes.Structure):_fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    m=M();m.length=ctypes.sizeof(m);require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and m.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,'RESOURCES')
    publish(output/'public.json',dict(config=asdict(c),fresh_s1=True,process_deadline=900,review_wait=180))
    for n in ('grants','ledgers','inspections'):(output/n).mkdir(exist_ok=False)
    manifest=read(OLD/'S1_EXECUTION_MANIFEST.json')
    manifest.update(fixture_runid=rid,budget_used_before=1,budget_used_after=2,remaining=7,source_hashes=source_hashes(),
        public_sha256=sha(output/'public.json'),baseline_sha256=sha(output/'baseline_5448.json'),dynamic_envelope=ENVELOPE,
        stages=['official fresh seed0010 independent ledgers','firstcurrent7queue BEFOREworkers','legitimateACTIVATE/RESTORE','complete ALLsource gate BEFOREswap/charge','sourcegate BEFOREpositiveinspection','real120s expiry withofficialsameboottelemetry alive',
        'independent actualdomain/source/READY bound review','quiesce,revalidate stricttelemetryenvelope + liveauthority/freshness','one actual2OS/PGblocked successor race','separatepositive successorinspection/fencehandover'],
        failure_policy='25ms requiredchildmonitor; stopallowned beforewait; no retry/no thirdfixture',protect_blocked_schema='phase5_test_6db373d934f2')
    publish(output/'S1_EXECUTION_MANIFEST.json',manifest)
    publish(output/'PREFLIGHT.json',dict(passed=True,RAM_available=m.available,disk_free=shutil.disk_usage(ROOT).free,historical=h.historical(),new_fixture_created=False))
    print('FRESH S1 PLAN PASS',flush=True)


def review_gate(output,name,admission=None):
    c=config(output);gate=read(output/name);frozen=source_hashes()
    require(gate['verdict']=='PASS' and gate['source_hashes']==frozen==read(output/'S1_EXECUTION_MANIFEST.json')['source_hashes']
        and gate['fixture_runid']==c.run_id and gate['manifest_sha256']==sha(output/'S1_EXECUTION_MANIFEST.json'),'FRESH_INDEPENDENT_GATE')
    if admission:require(gate['admission_sha256']==sha(output/admission),'FRESH_ACTUAL_ADMISSION_GATE')
    require(read(output/'S1_EXECUTION_MANIFEST.json')['public_sha256']==sha(output/'public.json'),'PUBLIC_SOURCE_BINDING')


def provision(output):
    git_gate(output);review_gate(output,'PRE_SETUP_REVIEW_APPROVAL.json');require(not no_owned(),'NO_ACTIVE_S1')
    h=helpers();require(h.snapshot(TARGET)==read(output/'baseline_5448.json'),'PREPROVISION_PROTECTION')
    require(not (output/'provision_intent.json').exists() and not (output/'private_s1.json').exists(),'ONE_FRESH_PROVISION')
    c=config(output);values,_=authority(c)
    publish(ALLOCATION_ONCE,dict(output=str(output),run_id=c.run_id,manifest_sha256=sha(output/'S1_EXECUTION_MANIFEST.json'),budget_after=2))
    from tools.g6_business.s1_scope import provision_and_seed
    private=provision_and_seed(ROOT,output,c,values['DATABASE_ADMIN_URL'],values['MIGRATION_DATABASE_URL'])
    seed=read(output/'seed_private.json')
    private.update(grant_key=secrets.token_urlsafe(36),callback_key=secrets.token_urlsafe(36),device_secret=secrets.token_urlsafe(36),**seed)
    publish(output/'private_s1.json',private)
    publish(output/'REAL_FIXTURE_ADMISSION.json',admit_fixture(output))
    snapshot=h.snapshot(TARGET);before=read(output/'baseline_5448.json')
    require({k:v for k,v in snapshot['schemas'].items() if k!=c.schema}==before['schemas'],'PROVISION_OLD_SCHEMAS')
    require([r for r in snapshot['roles'] if r[0]!=c.role]==before['roles'] and snapshot['membership']==before['membership'] and snapshot['defaults']==before['defaults'],'PROVISION_OLD_ROLES')
    require([r for r in snapshot['schema_inventory'] if r[1]!=c.schema]==before['schema_inventory'],'PROVISION_OLD_SCHEMA_ACL')
    require(not any((output/'ledgers').iterdir()),'NO_COPIED_LEDGER')
    publish(output/'PROVISIONED_SNAPSHOT.json',snapshot)
    publish(output/'PROVISION_VERIFICATION.json',dict(passed=True,fixture_budget_used=2,remaining=7,private_sha256=sha(output/'private_s1.json'),source_hashes=source_hashes(),old_schemas_roles_preserved=True))
    print('EXACTLY ONE FRESH FIXTURE PROVISIONED PASS',flush=True)


def execute(output):
    git_gate(output);review_gate(output,'SETUP_REVIEW_APPROVAL.json','REAL_FIXTURE_ADMISSION.json')
    require(sha(output/'private_s1.json')==read(output/'PROVISION_VERIFICATION.json')['private_sha256'],'PRIVATE_BINDING')
    require(not no_owned() and not (output/'setup_intent.json').exists(),'ONE_SETUP_NO_ACTIVE')
    require(helpers().snapshot(TARGET)==read(output/'PROVISIONED_SNAPSHOT.json'),'SETUP_STATE_DRIFT')
    run(output,continuation=False)


if __name__=='__main__':
    import argparse,traceback
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['plan','provision','execute']);p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output).resolve()
    require(out.is_relative_to(ROOT/'.local') and subprocess.run(['git','check-ignore','--quiet','--',str(out)],cwd=ROOT).returncode==0,'IGNORED_OUTPUT')
    try:globals()[a.stage](out)
    except Exception as e:
        path=out/('failure-'+a.stage+'.json')
        if path.exists():path=out/('failure-'+a.stage+'-'+uuid4().hex+'.json')
        publish(path,dict(type=type(e).__name__,code=str(e) if isinstance(e,Denied) else 'REDACTED_LIBRARY_ERROR',frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(e.__traceback__)]))
        print(json.dumps(dict(stage=a.stage,status='FAILED',type=type(e).__name__)),flush=True);raise SystemExit(1)
