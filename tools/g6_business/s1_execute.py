"""Explicit PC S1 driver. Prepare once, then setup/review/one-race; no retry.

Must be invoked with the workspace venv. No dotenv fallback even during imports.
"""
import os
os.environ['PYTHON_DOTENV_DISABLED']='1'
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config,Denied,require
from tools.g6_business.s1_vertical import read,publish

EXPECTED_HEAD='4472b388ed45e4a83b76ad1ae53e747e4dd23157'
TARGET='doi-pin-g6-df268aa6e107-db-1'
BASE=ROOT/'.local/pc-b1b/business-recovery-eaa2f60675e643afb288bb2c0c830405'


def source_hashes():
    paths=[*sorted((ROOT/'tools/g6_business').glob('*.py')),*sorted((ROOT/'tests').glob('test_s1_*.py'))]
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def helpers():
    spec=importlib.util.spec_from_file_location('s1_readonly_inventory',BASE/'verify.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def config(output):
    d=read(output/'public.json')['config']
    return Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(r) for r in d['routes'])}).validate()


def authority(c, output=None):
    if c.profile == 'laptop':
        from tools.g6_business.s1_profile import load_binding
        require(output is not None, 'EXPLICIT_LAPTOP_AUTHORITY')
        binding=load_binding(output)
        require(binding.config==c, 'LAPTOP_CONFIG_BINDING')
        return binding.authority()
    from dotenv import dotenv_values
    from tools.g6_business.provision import authority_parameters
    values=dotenv_values(ROOT/'.local/pc-b1b/g6-audit-3e07e0879382428eb4ccb8c232107d29/private.env')
    return values,authority_parameters(c,values['DATABASE_ADMIN_URL'],'postgres')


def admit_fixture(output):
    import psycopg
    from tools.g6_business.admission import admit
    from tools.g6_business.s1_scope import runtime_readonly
    c=config(output);private=read(output/'private_s1.json');_,admin=authority(c,output)
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000 -clock_timeout=5000') as a, runtime_readonly(c,private['runtime_password']) as r:
        return admit(c,a,r)


def prepare(output):
    """Finite allocation already exists. No duplicate role/schema adoption."""
    from dataclasses import asdict
    import ctypes,secrets
    from tools.g6_business.s1_scope import provision_and_seed
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==EXPECTED_HEAD,'HEAD')
    require(not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(),'INDEX')
    require(subprocess.run(['git','check-ignore','--quiet','--',str(output)],cwd=ROOT).returncode==0,'IGNORED_OUTPUT')
    manifest=read(output/'S1_EXECUTION_MANIFEST.json')
    require(manifest['scenario']=='S1_COMPETING_SUCCESSORS' and manifest['allocated']==1 and manifest['fixture_limit']==9,'FINITE_ALLOCATION')
    require(not (output/'public.json').exists() and not (output/'provision_intent.json').exists(),'NO_DUPLICATE_FIXTURE')
    h=helpers();rows=h.inventory();baseline=read(BASE/'docker_after.json')
    require(len(rows)==len(baseline)==16,'RETAINED_CONTAINER_COUNT')
    for old in baseline:
        actual=next(r for r in rows if r['id']==old['id'])
        require(all(actual[k]==old[k] for k in ('id','image','mounts','networks','ports','labels')),'RETAINED_IDENTITY')
    target=next(r for r in rows if r['name']==TARGET)
    require(target['state']=='running' and target['health']=='healthy','G6_HEALTH')
    publish(output/'docker_before.json',rows)
    for row in rows:
        if row['state']!='running':continue
        port=int(row['ports']['5432/tcp'][0]['HostPort'])
        snapshot=h.snapshot(row['id']);path=BASE/f'db_after_{port}.json'
        require(path.exists() and snapshot==read(path),'LIVE_PROTECTED_BASELINE:'+str(port))
        publish(output/f'protected_before_{port}.json',snapshot)
    class Memory(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    memory=Memory();memory.length=ctypes.sizeof(memory);require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)),'MEMORY_QUERY')
    require(memory.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,'RESOURCE_BUDGET')
    sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets)
        rid=manifest['fixture_runid'];c=Config(rid,'phase5_test_'+rid,'g6r_'+rid,'doi_pin_g6_df268aa6e107','7712160968488140838',ports,((ports[0],'GET','/health'),),profile='pc').validate()
        publish(output/'public.json',dict(config=asdict(c),process_deadline=900,review_wait=180))
    finally:
        for s in sockets:s.close()
    for name in ('grants','ledgers','inspections'):(output/name).mkdir(exist_ok=False)
    values,admin=authority(c)
    # Exact identity is checked inside official-wrapper provisioning immediately
    # before any CREATE. Fresh schema/role collisions fail without adoption.
    publish(output/'preflight.json',dict(passed=True,RAM_available=memory.available,disk_free=shutil.disk_usage(ROOT).free,containers=16,allocated_fixtures=1,remaining_budget=8))
    private=provision_and_seed(ROOT,output,c,values['DATABASE_ADMIN_URL'],values['MIGRATION_DATABASE_URL'])
    seed=read(output/'seed_private.json')
    private_s1=dict(runtime_password=private['runtime_password'],payment_key=private['payment_key'],
        grant_key=secrets.token_urlsafe(36),callback_key=secrets.token_urlsafe(36),device_secret=secrets.token_urlsafe(36),**seed)
    publish(output/'private_s1.json',private_s1)
    publish(output/'REAL_FIXTURE_ADMISSION.json',admit_fixture(output))
    publish(output/'provisioned_snapshot.json',h.snapshot(TARGET))
    print(json.dumps(dict(prepare='PASS',schema=c.schema,role=c.role,fixture_budget_used=1)),flush=True)


def run(output,*,continuation=False,_laptop_dispatch=None):
    """Actual live setup controls, bounded independent gate, one race, retain all."""
    import psycopg
    from tools.g6_business.s1_scope import launch_s1
    c=config(output);require((output/'REAL_FIXTURE_ADMISSION.json').exists(),'LIVE_ADMISSION_REQUIRED')
    if c.profile == 'laptop':
        from tools.g6_business.s1_profile import load_binding
        from tools.g6_business.s1_dispatch import take_dispatch
        take_dispatch(output,_laptop_dispatch)
        binding=load_binding(output)
        binding.validate_consumed()
    require(continuation==('continuation_origin' in read(output/'public.json')),'NO_BLIND_SETUP_REPLAY')
    if continuation:require((output/'continuation_authorization_consumed.json').exists(),'CONTINUATION_APPROVAL_REQUIRED')
    require(not (output/'setup_intent.json').exists(),'NO_SETUP_RETRY')
    frozen=source_hashes();publish(output/'source_execution.json',frozen)
    publish(output/'setup_intent.json',dict(retries=0,source_hashes=frozen))
    # Sentinel injection proves explicit env filtering on actual writable children.
    os.environ.update(DATABASE_ADMIN_URL='S1_PRIVILEGED_SENTINEL',MIGRATION_DATABASE_URL='S1_PRIVILEGED_SENTINEL',HTTP_PROXY='S1_PRIVILEGED_SENTINEL')
    sliced=launch_s1(output,c)
    def operation():
        if getattr(sliced,"remaining_x05",False):return sliced.execute_reviewed(frozen)
        if continuation:sliced.continue_partial_setup()
        else:sliced.setup()
        fresh=read(output/'public.json').get('fresh_s1') is True
        if fresh:sliced.review_ready()
        else:sliced.freeze_race_prestate()
        publish(output/'setup_admission.json',admit_fixture(output))
        digest=lambda name:hashlib.sha256((output/name).read_bytes()).hexdigest()
        fields=(dict(review_before_sha256=digest('review_before.json'),review_source_sha256=digest('review_source.json'),**read(output/'REVIEW_DOMAIN_READY.json')) if fresh
            else dict(race_before_sha256=digest('race_before.json'),prestate_sha256=digest('RACE_PRESTATE_READY.json')))
        publish(output/'READY_FOR_FINAL_REVIEW.json',dict(passed=True,source_hashes=frozen,supervisor_pid=os.getpid(),processes={k:p.pid for k,p in sliced.procs.items()},
            fixture_runid=c.run_id,schema=c.schema,setup_complete_sha256=digest('setup_complete.json'),
            setup='actual owned login/write/command NACK/charge/receipt/fence',race_attempts=0,**fields))
        end=time.monotonic()+180
        while not (output/'FINAL_REVIEW_APPROVAL.json').exists():
            require(time.monotonic()<end,'FINAL_REVIEW_TIMEOUT')
            sliced.s.check_required()
            time.sleep(.1)
        gate=read(output/'FINAL_REVIEW_APPROVAL.json')
        require(gate['verdict']=='PASS' and gate['source_hashes']==frozen and source_hashes()==frozen,'INDEPENDENT_FINAL_GATE')
        require(gate['fixture_runid']==c.run_id and gate['schema']==c.schema and gate['scenario']=='S1_COMPETING_SUCCESSORS'
            and gate['manifest_sha256']==digest('S1_EXECUTION_MANIFEST.json')
            and gate['admission_sha256']==digest('setup_admission.json')
            and gate['ready_sha256']==digest('READY_FOR_FINAL_REVIEW.json'),'REVIEW_FIXTURE_EVIDENCE_BINDING')
        if fresh:
            from tools.g6_business.s1_review_envelope import ENVELOPE
            require(gate['dynamic_envelope']==ENVELOPE and gate['stable_projection_sha256']==fields['stable_projection_sha256'],'REVIEW_DYNAMIC_APPROVAL_REQUIRED')
            sliced.freeze_race_prestate(wait_expiry=False);sliced.revalidate_final_review()
        publish(output/'race_authorization_consumed.json',dict(source_hashes=frozen,one_race=True,retries=0))
        _,admin=authority(c,output)
        def observer(holder):
            from psycopg.rows import dict_row
            with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=1500 -clock_timeout=500',row_factory=dict_row,autocommit=True) as db:
                return db.execute('SELECT pid,application_name,backend_xid,wait_event_type,wait_event,pg_blocking_pids(pid) blockers FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))',(holder,)).fetchall()
        return sliced.race(observer)
    from tools.g6_business.s1_failure import execute_with_lifecycle
    assertions=execute_with_lifecycle(sliced,operation)
    publish(output/'S1_VERTICAL_RESULT.json',dict(passed=True,assertions=assertions,executed=1,retries=0))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=('prepare','run'));parser.add_argument('--output',required=True);a=parser.parse_args()
    output=Path(a.output).resolve();require(output.is_relative_to(ROOT/'.local'),'OUTPUT_SCOPE')
    try:globals()[a.stage](output)
    except Exception as e:
        import traceback
        publish(output/('failure-'+a.stage+'.json'),dict(type=type(e).__name__,code=str(e) if isinstance(e,Denied) else 'REDACTED_LIBRARY_ERROR',frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(e.__traceback__)]))
        print(json.dumps(dict(stage=a.stage,status='FAILED',type=type(e).__name__)),flush=True);return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
