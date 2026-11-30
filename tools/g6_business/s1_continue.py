"""One exact QR-committed fixture continuation. No prepare/seed/reset entrypoint."""
import os
os.environ['PYTHON_DOTENV_DISABLED']='1'
from pathlib import Path
import sys,json,hashlib,subprocess,socket,shutil,secrets,argparse,ctypes
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config,Denied,require
from tools.g6_business.s1_vertical import CONTINUATION_ORIGIN as OLD,read,publish
from tools.g6_business.s1_execute import helpers,config,admit_fixture,authority,source_hashes,run


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def admit(output):
    import psycopg
    require(not (output/'public.json').exists(),'EXCLUSIVE_ADMISSION')
    original=read(OLD/'public.json')['config']
    require(original['run_id']=='6db373d934f2' and original['schema']=='phase5_test_6db373d934f2' and original['role']=='g6r_6db373d934f2','EXACT_PARTIAL_FIXTURE')
    require(read(OLD/'failure-run.json')['code']=='S1_HTTP:201:None' and not (OLD/'race_intent.json').exists(),'EXACT_FAILED_STAGE')
    seal=read(OLD/'EVIDENCE_SHA256.json')['files']
    require(all(sha(OLD/p)==v for p,v in seal.items()),'ORIGINAL_FAILED_SEAL')
    h=helpers();rows=h.inventory();before=read(OLD/'docker_before.json')
    require(len(rows)==len(before)==16,'RETAINED_DOCKER_COUNT')
    identity_keys=('id','name','image','image_reference','mounts','networks','ports','labels','restart_policy','postgres_image_version')
    lifecycle=[]
    for previous in before:
        current=next((r for r in rows if r['id']==previous['id']),None)
        require(current is not None and all(current[k]==previous[k] for k in identity_keys),'RETAINED_DOCKER_IDENTITY')
        require(current['state']==previous['state'] and current['health']==previous['health'],'RETAINED_DOCKER_STATE')
        lifecycle.append(dict(id=current['id'],previous_start=previous['started_at'],current_start=current['started_at'],restart_count=current['restart_count']))
    publish(output/'RETAINED_LIFECYCLE.json',lifecycle)
    publish(output/'docker_before.json',rows)
    for p in sorted(OLD.glob('protected_after_*.json')):
        port=int(p.stem.rsplit('_',1)[1]);row=next(x for x in rows if x['ports']=={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort=str(port))]})
        snap=h.snapshot(row['id']);require(snap==read(p),'ACTUAL_POSTFAILURE_SNAPSHOT:'+str(port));publish(output/('baseline_'+str(port)+'.json'),snap)
    command="@(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?(\\.exe)?$' -and $_.CommandLine -match 's1_vertical.py|s1_execute.py run|s1_continue.py execute' } | Select-Object ProcessId,ParentProcessId) | ConvertTo-Json"
    require(not json.loads(subprocess.check_output(['powershell.exe','-Command',command]).decode() or '[]'),'NO_LEFTOVER_CHILDREN')
    sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets)
        original.update(ports=ports,routes=[(ports[0],'GET','/health')])
        c=Config(**{**original,'ports':ports,'routes':tuple(tuple(v) for v in original['routes'])}).validate()
        publish(output/'public.json',dict(config=original,continuation_origin=str(OLD),process_deadline=900,review_wait=180))
    finally:
        for s in sockets:s.close()
    private=read(OLD/'private_s1.json');private['grant_key']=secrets.token_urlsafe(36)
    publish(output/'private_s1.json',private)
    publish(output/'S1_EXECUTION_MANIFEST.json',read(OLD/'S1_EXECUTION_MANIFEST.json'))
    for name in ('grants','inspections'):(output/name).mkdir(exist_ok=False)
    _,admin=authority(c)
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000') as db:
        require(db.execute("SELECT count(*) FROM pg_stat_activity WHERE usename=%s",(c.role,)).fetchone()[0]==0,'NO_ACTIVE_RUNTIME_SESSIONS')
    publish(output/'REAL_FIXTURE_ADMISSION.json',admit_fixture(output))
    # Archive sealed physical files BEFORE adopting existing authoritative paths.
    archive=output/'archived_failed_ledgers';archive.mkdir(exist_ok=False);provenance={}
    for p in sorted((OLD/'ledgers').iterdir()):
        if not p.is_file():continue
        data=p.read_bytes();copy=archive/p.name
        with copy.open('xb') as f:f.write(data)
        provenance[str(p)]=dict(archive=str(copy),sha256=hashlib.sha256(data).hexdigest())
    publish(output/'LEDGER_ARCHIVE_PROVENANCE.json',provenance)
    from tools.g6_business.s1_scope import runtime_readonly
    from psycopg import sql
    with runtime_readonly(c,private['runtime_password']) as db:
        names=['users','auth_sessions','qr_challenges','audit_events','swap_transactions','payments','refunds','refund_attempts','outbox_messages','recovery_cases','recovery_operations','recovery_attestations','refund_eligibility_certificates','refund_certificate_redemptions','device_commands','resource_reservations']
        counts={n:db.execute(sql.SQL('SELECT count(*) FROM {}.{}').format(sql.Identifier(c.schema),sql.Identifier(n))).fetchone()[0] for n in names}
        require(counts==read(OLD/'POST_FAILURE_VERIFICATION.json')['owned_partial_counts'],'EXACT_PARTIAL_COUNTS')
        qr=db.execute(sql.SQL('SELECT id,expires_at,expires_at<=clock_timestamp(),consumed_at FROM {}.qr_challenges').format(sql.Identifier(c.schema))).fetchall()
        require(len(qr)==1 and qr[0][2] and qr[0][3] is None,'EXPIRED_UNUSED_QR_ONLY')
        sessions=db.execute(sql.SQL('SELECT id,user_id,expires_at,expires_at>clock_timestamp(),revoked_at FROM {}.auth_sessions ORDER BY id').format(sql.Identifier(c.schema))).fetchall()
        from app.seed import demo_id
        require(db.execute(sql.SQL('SELECT lifecycle FROM {}.batteries WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id('S01:battery:2'),)).fetchone()==('IN_SERVICE',),'PRIOR_ACTIVATE_COMMITTED')
        for n in (1,2):require(db.execute(sql.SQL('SELECT service_state FROM {}.compartments WHERE id=%s').format(sql.Identifier(c.schema)),(demo_id('S01:slot:'+str(n)),)).fetchone()==('ACTIVE',),'PRIOR_RESTORE_COMMITTED')
    import sqlite3
    logical={}
    for name in ('S01.sqlite3','payment.sqlite3'):
        path=OLD/'ledgers'/name
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            tables=[v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name<>'sqlite_sequence' ORDER BY name")]
            logical[name]={t:db.execute('SELECT * FROM "'+t+'" ORDER BY 1').fetchall() for t in tables}
    publish(output/'ORIGINAL_LEDGER_LOGICAL.json',logical)
    require(len(logical['S01.sqlite3']['events'])==7 and not logical['S01.sqlite3']['commands'] and not logical['S01.sqlite3']['recovery_station_fence'] and not logical['payment.sqlite3']['charges'],'EXPECTED_UNFINISHED_LEDGER')
    class M(ctypes.Structure):_fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    m=M();m.length=ctypes.sizeof(m);require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and m.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,'RESOURCES')
    publish(output/'PARTIAL_FIXTURE_ADMISSION.json',dict(passed=True,counts=counts,old_qr=qr,old_sessions=sessions,raw_old_bearers_not_retained=True,
        plan='New login TECH/CUSTOMER; preserve old sessions. Fresh201 QR after naturalexpiry; no ACTIVATE/RESTORE replay. Exact same authoritative ledgers,new real boot; fulltelemetry beforeworker.',RAM_available=m.available,remaining_fixture_budget=8))
    print('PARTIAL FIXTURE ADMISSION PASS',flush=True)


def execute(output):
    c=config(output);require(c.run_id=='6db373d934f2' and read(output/'PARTIAL_FIXTURE_ADMISSION.json')['passed'],'EXACT_ADMITTED_CONTINUATION')
    approval=read(output/'CONTINUATION_REVIEW_APPROVAL.json');frozen=source_hashes()
    require(approval['verdict']=='PASS' and approval['source_hashes']==frozen and approval['fixture_runid']==c.run_id
        and approval['admission_sha256']==sha(output/'PARTIAL_FIXTURE_ADMISSION.json')
        and approval['manifest_sha256']==sha(output/'S1_EXECUTION_MANIFEST.json'),'CONTINUATION_REVIEW_BINDING')
    publish(OLD/'CONTINUATION_ONCE_6db373d934f2.json',dict(output=str(output),source_hashes=frozen,original_failed_manifest_sha256=sha(OLD/'EVIDENCE_SHA256.json')))
    publish(output/'continuation_authorization_consumed.json',approval)
    run(output,continuation=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('stage',choices=('admit','execute'));p.add_argument('--output',required=True);a=p.parse_args();output=Path(a.output).resolve()
    require(output.is_relative_to(ROOT/'.local') and subprocess.run(['git','check-ignore','--quiet','--',str(output)],cwd=ROOT).returncode==0,'IGNORED_OUTPUT')
    try:globals()[a.stage](output)
    except Exception as e:
        import traceback
        publish(output/('failure-'+a.stage+'.json'),dict(type=type(e).__name__,code=str(e) if isinstance(e,Denied) else 'REDACTED_LIBRARY_ERROR',frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(e.__traceback__)]))
        print(json.dumps(dict(stage=a.stage,status='FAILED',type=type(e).__name__)),flush=True);return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
