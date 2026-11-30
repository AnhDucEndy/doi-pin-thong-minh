"""One authorized prelogin clean-seeded fixture execution. NO provision/seed route."""
import os
os.environ['PYTHON_DOTENV_DISABLED']='1'
from pathlib import Path
import sys,json,hashlib,subprocess,socket,secrets,sqlite3,ctypes,shutil
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config,Denied,require,atomic_json
from tools.g6_business.s1_execute import helpers,source_hashes,config,admit_fixture,authority,run,TARGET,EXPECTED_HEAD
from tools.g6_business.s1_vertical import read,publish
from tools.g6_business.s1_failure import exception_info,failure_report
PRIOR=ROOT/'.local/pc-b1b/s1-fresh-909955d5ec3243ef89ae011e0c4a5381'
SETUP_ONCE=ROOT/'.local/pc-b1b/s1-journal-867db4e8-setup.once.json'


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def no_owned():
    command="ConvertTo-Json -InputObject @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?(\\.exe)?$' -and $_.CommandLine -match 's1_vertical.py|s1_execute.py run|s1_continue.py execute|s1_recovery02.py execute|s1_fresh.py execute|s1_journal.py execute' } | Select-Object ProcessId,ParentProcessId)"
    rows=json.loads(subprocess.check_output(['powershell.exe','-Command',command]).decode())
    return [r for r in rows if r['ProcessId'] not in (os.getpid(),os.getppid())]


def git_gate(output):
    b=read(output/'SOURCE_BEFORE.json')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==b['head']==EXPECTED_HEAD,'HEAD')
    require(subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).decode().strip()==b['branch'],'BRANCH')
    require(sha(ROOT/'.git/index')==b['index'] and not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(),'INDEX')
    require(sha(ROOT/'.env')==b['env'] and sha(ROOT/'docs/PHASE8A_NFR06_AUDIT_COVERAGE.json')==b['audit'],'PRIVATE_ARTIFACT_PRESERVATION')


def logical_mock(path):
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        return dict(charges=db.execute('SELECT * FROM charges ORDER BY provider_key').fetchall(),callbacks=db.execute('SELECT * FROM callback_deliveries ORDER BY event_id').fetchall())


def admit(output):
    git_gate(output);require(not no_owned(),'NO_OWNED_PROCESS');require(not SETUP_ONCE.exists(),'ONE_NEW_SETUP_AUTHORIZATION')
    require(not (output/'public.json').exists(),'EXCLUSIVE_ADMISSION')
    require(all(sha(PRIOR/p)==h for p,h in read(PRIOR/'EVIDENCE_SHA256.json')['files'].items()),'PRIOR259_PRESERVATION')
    require(sha(PRIOR/'processes/event_0009.json')=='4a1dbfcd32413180569806c9bcdff55ec4e993ca9c7b495df60ef5ec8acbd4e0','MALFORMED_ORIGINAL_PRESERVED')
    require(read(PRIOR/'execution_exit.json')['exit']==1 and not (PRIOR/'race_intent.json').exists(),'EXACT_PRELOGIN_FAILURE')
    h=helpers();rows=h.inventory();previous=read(PRIOR/'docker_after.json')
    keys=('id','name','image','image_reference','mounts','networks','ports','labels','restart_policy','postgres_image_version','state','health')
    require(len(rows)==len(previous)==16,'RETAINED_COUNT')
    for b in previous:
        a=next((r for r in rows if r['id']==b['id']),None)
        require(a is not None and all(a[k]==b[k] for k in keys),'RETAINED_IDENTITY_STATE')
    publish(output/'docker_before.json',rows)
    for path in sorted(PRIOR.glob('protected_after_*.json')):
        port=int(path.stem.rsplit('_',1)[1]);row=next(r for r in rows if r['ports']=={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort=str(port))]})
        snap=h.snapshot(row['id']);require(snap==read(path),'PROTECTED_BASELINE:'+str(port));publish(output/f'baseline_{port}.json',snap)
    require(read(output/'baseline_5448.json')==read(PRIOR/'PROVISIONED_SNAPSHOT.json'),'EXACT_CLEAN_SEEDED_DATABASE')
    original=read(PRIOR/'public.json')['config']
    sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets);original.update(ports=ports,routes=[(ports[0],'GET','/health')])
    finally:
        for s in sockets:s.close()
    c=Config(**{**original,'ports':ports,'routes':tuple(tuple(v) for v in original['routes'])}).validate()
    require((c.run_id,c.schema,c.role)==('add4db6f26ea','phase5_test_add4db6f26ea','g6r_add4db6f26ea'),'EXACT_EXISTING_FIXTURE')
    require(not (PRIOR/'ledgers/S01.sqlite3').exists(),'DEVICE_LEDGER_NOT_CREATED')
    archive=output/'original_mock_ledger_archive';archive.mkdir(exist_ok=False);provenance={}
    for p in sorted((PRIOR/'ledgers').iterdir()):
        require(p.is_file() and p.name in ('payment.sqlite3','payment.sqlite3-wal','payment.sqlite3-shm'),'EXACT_EXISTING_MOCK_LEDGER')
        data=p.read_bytes();target=archive/p.name
        with target.open('xb') as f:f.write(data)
        provenance[str(p)]=dict(archive=str(target),sha256=hashlib.sha256(data).hexdigest())
    publish(output/'MOCK_LEDGER_ARCHIVE_PROVENANCE.json',provenance)
    mock=logical_mock(PRIOR/'ledgers/payment.sqlite3');require(not mock['charges'] and not mock['callbacks'],'EXACT_EMPTY_MOCK_LEDGER')
    publish(output/'MOCK_LEDGER_BEFORE.json',mock)
    private=read(PRIOR/'private_s1.json');private['grant_key']=secrets.token_urlsafe(36)
    publish(output/'private_s1.json',private)
    publish(output/'public.json',dict(config=original,fresh_s1=True,seeded_fixture_origin=str(PRIOR),process_deadline=900,review_wait=180))
    for name in ('grants','inspections'):(output/name).mkdir(exist_ok=False)
    publish(output/'REAL_FIXTURE_ADMISSION.json',admit_fixture(output))
    _,admin=authority(c)
    import psycopg
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000 -clock_timeout=5000') as db:
        require(db.execute('SELECT count(*) FROM pg_stat_activity WHERE usename=%s',(c.role,)).fetchone()==(0,),'NO_RUNTIME_SESSIONS')
    owned=read(output/'baseline_5448.json')['schemas'][c.schema]['data'];counts={n:v[0] for n,v in owned.items()}
    require(counts['users']==3 and counts['device_events']==10 and all(counts[n]==0 for n in ('auth_sessions','audit_events','qr_challenges','swap_transactions','payments','recovery_cases','recovery_operations','recovery_attestations','device_commands','resource_reservations','outbox_messages','refunds')),'CLEAN_SEEDED_COUNTS')
    class M(ctypes.Structure):_fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    m=M();m.length=ctypes.sizeof(m);require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and m.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,'RESOURCES')
    controls=read(output/'ACTUAL_PATH_CONTROL_SUMMARY.json');require(controls['passed'],'MANDATORY_CONTROLS')
    admission=dict(passed=True,fixture=c.run_id,schema=c.schema,role=c.role,counts=counts,budget_used=2,remaining=7,no_provision=True,
        baseline_sha256=sha(output/'baseline_5448.json'),ledger_sha256=sha(output/'MOCK_LEDGER_BEFORE.json'),runtime_sha256=sha(output/'REAL_FIXTURE_ADMISSION.json'),
        public_sha256=sha(output/'public.json'),private_sha256=sha(output/'private_s1.json'),control_summary_sha256=sha(output/'ACTUAL_PATH_CONTROL_SUMMARY.json'),RAM_available=m.available,disk_free=shutil.disk_usage(ROOT).free)
    publish(output/'CLEAN_SEEDED_ADMISSION.json',admission)
    manifest=read(PRIOR/'S1_EXECUTION_MANIFEST.json');manifest.update(generation='JOURNAL_RECOVERY',source_hashes=source_hashes(),
        public_sha256=sha(output/'public.json'),admission_sha256=sha(output/'CLEAN_SEEDED_ADMISSION.json'),no_provision=True,budget_used_after=2,
        exact_entry='new one-use prelogin setup on SAME clean seeded fixture; original mockledger adopted, nodevicehistory copied',
        controls_sha256=sha(output/'ACTUAL_PATH_CONTROL_SUMMARY.json'))
    publish(output/'S1_EXECUTION_MANIFEST.json',manifest)
    publish(output/'PRE_EXECUTION_PRESERVATION.json',dict(passed=True,historical=h.historical(),source_hashes=source_hashes(),prior259_verified=True))
    print('EXISTING CLEAN SEEDED ADMISSION PASS; NO PROVISION',flush=True)


def execute(output):
    git_gate(output);c=config(output);gate=read(output/'SETUP_REVIEW_APPROVAL.json');frozen=source_hashes();manifest=read(output/'S1_EXECUTION_MANIFEST.json')
    require(gate['verdict']=='PASS' and gate['source_hashes']==frozen==manifest['source_hashes'] and gate['fixture_runid']==c.run_id
        and gate['manifest_sha256']==sha(output/'S1_EXECUTION_MANIFEST.json') and gate['admission_sha256']==sha(output/'CLEAN_SEEDED_ADMISSION.json'),'NEW_INDEPENDENT_SETUP_GATE')
    admission=read(output/'CLEAN_SEEDED_ADMISSION.json')
    require(admission['public_sha256']==sha(output/'public.json') and admission['private_sha256']==sha(output/'private_s1.json') and admission['control_summary_sha256']==sha(output/'ACTUAL_PATH_CONTROL_SUMMARY.json'),'CONFIG_CONTROL_BINDING')
    require(not no_owned() and not (output/'setup_intent.json').exists(),'NO_ACTIVE_SETUP_RETRY')
    require(helpers().snapshot(TARGET)==read(output/'baseline_5448.json') and logical_mock(PRIOR/'ledgers/payment.sqlite3')==read(output/'MOCK_LEDGER_BEFORE.json')
        and not (PRIOR/'ledgers/S01.sqlite3').exists(),'IMMEDIATE_STATE_BINDING')
    atomic_json(SETUP_ONCE,dict(output=str(output),fixture=c.run_id,manifest_sha256=sha(output/'S1_EXECUTION_MANIFEST.json'),source_hashes=frozen))
    publish(output/'new_setup_authorization_consumed.json',gate)
    run(output,continuation=False)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['admit','execute']);p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output).resolve()
    require(out.is_relative_to(ROOT/'.local') and subprocess.run(['git','check-ignore','--quiet','--',str(out)],cwd=ROOT).returncode==0,'IGNORED_OUTPUT')
    try:globals()[a.stage](out)
    except BaseException as error:
        failure_report(out,'CLI_FAILURE_'+a.stage,dict(error=exception_info(error),primary_report_exists=(out/'PRIMARY_FAILURE.json').exists()))
        print(json.dumps(dict(stage=a.stage,status='FAILED',type=type(error).__name__)),flush=True);raise SystemExit(1)
