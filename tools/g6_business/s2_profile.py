"""Finite, fresh S2/X06 authority. Separate budget; no S1 adoption or recovery."""
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os
import subprocess
import sys
from uuid import UUID

from .adapter import Config, require, atomic_json
from .s1_dispatch import issue_dispatch, take_dispatch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
BRANCH = 'wip/phase8b-b1b-transfer-20261119'
HEAD = '128441a601af15ca3a1cfafea404b585edf2fdb9'
BASE = ROOT / '.local/s2-laptop'
CAP = 6
SCENARIOS = {1:'VERIFY_NEW_DELIVERY', 2:'RESUME_RETURN', 3:'RESUME_SUPPLY',
             4:'FOREIGN_OBJECT_02', 5:'NO_EFFECT_CLOSURE_02', 6:'REFUND_FIRST'}


def read(path): return json.loads(Path(path).read_text(encoding='utf8'))
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hashes():
    paths = {*ROOT.glob('tools/g6_business/*.py'), *ROOT.glob('tests/test_s2_*.py'),
             *ROOT.glob('services/backend/app/**/*.py'),
             *ROOT.glob('services/backend/alembic/versions/*.py'),
             *ROOT.glob('simulators/**/*.py'),ROOT/'tools/provision_database.py',
             ROOT/'services/backend/alembic.ini',ROOT/'doi-pin-giai-doan-2/database/schema.sql',
             ROOT/'doi-pin-giai-doan-2/contracts/openapi.yaml',
             ROOT/'.local/g6-laptop/fixture3_20261130.py',
             ROOT/'doi-pin-giai-doan-2/contracts/demo-config.approved.yaml',
             ROOT/'doi-pin-giai-doan-2/handoff/decisions.approved.json'}
    paths.update(ROOT/r['path'] for r in read(ROOT/'docs/implementation-contracts/P8-REF-0.1/freeze_manifest.json')['files']
                 if r['path']!='docs/IMPLEMENTATION_STATUS.md')
    return {str(p.relative_to(ROOT)):sha(p) for p in sorted(paths)}


def process_gate():
    from . import s1_process_guard as g
    evidence=g.inventory(ROOT,sys.orig_argv)
    require(not evidence['survivors'],'S2_EXISTING_PROCESS')
    # Additional restriction, confined to this S2 controller. Keep S1's exact
    # native launcher/creation/argv proof and never broaden its exclusions.
    import re
    command="$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.Name -match '^python' -and $_.CommandLine -match 's2_profile|s2_child|s2_x06' } | Select-Object ProcessId,ParentProcessId) | ConvertTo-Json -Compress"
    result=subprocess.run(['powershell','-NoProfile','-Command',command],capture_output=True,timeout=15)
    require(result.returncode==0,'S2_NATIVE_CIM_REQUIRED')
    rows=json.loads(result.stdout.decode('utf8').strip() or '[]');rows=rows if isinstance(rows,list) else [rows]
    survivors=[r for r in rows if r['ProcessId'] not in (evidence['current_pid'],evidence['excluded_launcher_pid'])]
    require(not survivors,'S2_SURVIVING_PROCESS')
    return {**evidence,'additional_S2_survivors':survivors}


def resources():
    import ctypes,shutil
    class Memory(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    memory=Memory();memory.length=ctypes.sizeof(memory)
    require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)),'S2_MEMORY_QUERY')
    disk=shutil.disk_usage(ROOT).free
    require(memory.available>2*1024**3 and disk>2*1024**3,'S2_RESOURCE_BUDGET')
    return dict(RAM_available=memory.available,disk_free=disk)


def snapshot(url):
    # Reuse the tested read-only G6 snapshot; do not call its main/provision path.
    import importlib.util
    spec=importlib.util.spec_from_file_location('s2_g6_readonly_snapshot',ROOT/'.local/g6-laptop/fixture3_20261130.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.snapshot(url)


def plan(output):
    from dataclasses import asdict
    from uuid import uuid4
    from dotenv import dotenv_values
    import re,socket
    output=Path(output).resolve();match=re.fullmatch(r's2-0([1-6])-([a-f0-9]{12})',output.name)
    require(output.parent==BASE and match is not None and not output.exists(),'S2_NEW_PLAN')
    index=int(match[1]);runid=match[2]
    require(index==1,'S2_REMAINING_BINDING_NOT_YET_IMPLEMENTED')
    git_binding();processes=process_gate();budget=resources()
    directory=BASE/'authorizations';directory.mkdir(parents=True,exist_ok=True)
    approval=read(directory/'USER_S2_BUDGET_APPROVAL_20261204.json')
    require(approval['namespace']=='S2_X06' and approval['approved_cap']==6
        and approval['approved_by']=='USER' and approval['retries']==0 and approval['S1_closed_cap']==12,'S2_USER_BUDGET_APPROVAL')
    require(not list(directory.glob('*.allocation.once.json')),'S2_EXPECTED_ALLOCATION_ZERO')
    values=dotenv_values(ROOT/'.local/g6-laptop/credentials.env',interpolate=False)
    before=snapshot(values['DATABASE_ADMIN_URL'])
    require('phase5_test_'+runid not in before['data'] and not any(r[0]=='g6r_'+runid for r in before['roles']),'S2_COLLISION')
    sockets=[socket.socket() for _ in range(3)]
    try:
        for s in sockets:s.bind(('127.0.0.1',0))
        ports=tuple(s.getsockname()[1] for s in sockets)
    finally:
        for s in sockets:s.close()
    config=Config(runid,'phase5_test_'+runid,'g6r_'+runid,'g6_laptop','7712738307604140070',ports,
        ((ports[0],'GET','/health'),),profile='laptop').validate()
    output.mkdir(exist_ok=False)
    require(subprocess.run(['git','check-ignore','--quiet','--',str(output)],cwd=ROOT).returncode==0,'S2_OUTPUT_PRIVATE')
    for d in ('grants','ledgers','inspections','barriers'):(output/d).mkdir()
    with (output/'authority.env').open('x',encoding='utf8') as f:
        f.write('\n'.join(k+'='+values[k] for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL'))+'\n')
    atomic_json(output/'public.json',dict(config=asdict(config),fresh_s2=True))
    atomic_json(output/'S2_EXECUTION_MANIFEST.json',dict(namespace='S2_X06',index=index,cap=CAP,scenario=SCENARIOS[index],
        budget_before=index-1,budget_after=index,fixture=runid,head=HEAD,workspace=str(ROOT),source_hashes=source_hashes(),
        setup_limit=1,execution_limit=1,retry_limit=0,provider_refund_dispatch=False,
        authority_sha256=sha(output/'authority.env'),budget_approval_sha256=sha(directory/'USER_S2_BUDGET_APPROVAL_20261204.json'),
        prerequisite='actual charge/old-return/pickup; original supply-event withholding and natural60s; current read-only possession proof',
        orders='Admin rollback -> one legacy commit -> Admin rollback',preserve_s1_cap=12))
    atomic_json(output/'CLUSTER_BEFORE.json',before)
    files={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'.local/s1-laptop').rglob('*')) if p.is_file()}
    atomic_json(output/'S1_PRESERVATION_BEFORE.json',files)
    atomic_json(output/'PLAN_READINESS.json',dict(passed=True,resources=budget,processes=processes,allocation=0))
    print(json.dumps(dict(plan='PASS',output=str(output.relative_to(ROOT)),scenario=SCENARIOS[index],allocation=0)))


def provision(output):
    import secrets,psycopg,sqlite3
    from psycopg import sql
    from .s1_scope import provision_and_seed,runtime_readonly
    from .admission import admit
    from .s1_ledger_observer import seal_new_clone,assert_empty
    p=Profile.load(output);o=p.output;gate=read(o/'PROVISION_REVIEW_APPROVAL.json')
    require(gate['verdict']=='PASS' and gate['reviewer']=='independent_setup_review'
        and gate['manifest_sha256']==sha(o/'S2_EXECUTION_MANIFEST.json')
        and gate['source_hashes']==source_hashes() and gate['fixture']==p.config.run_id,'S2_PROVISION_REVIEW')
    fresh_window(gate);process_gate();resources()
    values,admin=p.authority()
    require(snapshot(values['DATABASE_ADMIN_URL'])==read(o/'CLUSTER_BEFORE.json'),'S2_PREPROVISION_CLUSTER_UNCHANGED')
    # Global S2 allocation consumes its slot BEFORE any CREATE; failures never retry.
    atomic_json(BASE/'authorizations'/f's2-{p.manifest["index"]:02d}.allocation.once.json',dict(
        fixture=p.config.run_id,output=str(o),index=p.manifest['index'],cap=CAP,manifest_sha256=sha(o/'S2_EXECUTION_MANIFEST.json')))
    private=provision_and_seed(ROOT,o,p.config,values['DATABASE_ADMIN_URL'],values['MIGRATION_DATABASE_URL'])
    private.update(grant_key=secrets.token_urlsafe(36),callback_key=secrets.token_urlsafe(36),
        device_secret=secrets.token_urlsafe(36),**read(o/'seed_private.json'))
    atomic_json(o/'private_s1.json',private)
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000') as a, runtime_readonly(p.config,private['runtime_password']) as r:
        actual=admit(p.config,a,r);atomic_json(o/'REAL_FIXTURE_ADMISSION.json',actual)
        from tools.provision_database import columns_for
        tables=columns_for('0010_no_delivery_eligibility')
        seeded={t:list(r.execute(sql.SQL("SELECT count(*),md5(COALESCE(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) FROM {} t").format(sql.Identifier(p.config.schema,t))).fetchone()) for t in tables}
        require(len(seeded)==39,'S2_SEEDED_39')
        atomic_json(o/'CLEAN_SEEDED_ADMISSION.json',dict(passed=True,seeded_digests=seeded,source_hashes=source_hashes(),fixture=p.config.run_id))
    # Trusted creation only, deterministic close before Windows exclusive seal.
    from simulators.payment.main import Ledger
    Ledger(o/'ledgers/payment.sqlite3')  # Official constructor closes its connection.
    own=seal_new_clone(o/'ledgers/payment.sqlite3',p.config.run_id,sha(o/'ledgers/payment.sqlite3'),sha(o/'provision_completed.json'),official_creation=True)
    atomic_json(o/'LEDGER_OBSERVER_OWNERSHIP.json',own);assert_empty(o/'ledgers/payment.sqlite3',own)
    atomic_json(o/'PROVISION_ADMISSION_COMPLETED.json',dict(passed=True,revision='0010_no_delivery_eligibility',fixture=p.config.run_id))
    print(json.dumps(dict(provision='PASS',fixture=p.config.run_id,allocated=p.manifest['index'],cap=CAP)))


def git_binding():
    require(subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).decode().strip()==BRANCH,'S2_BRANCH')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==HEAD,'S2_HEAD')
    require(not subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT).strip(),'S2_INDEX')


def fresh_window(gate, maximum=600):
    issued, expiry = (datetime.fromisoformat(gate[k]) for k in ('issued_at','not_after'))
    require(issued.tzinfo is not None and expiry.tzinfo is not None
            and 0 < (expiry-issued).total_seconds() <= maximum
            and issued <= datetime.now(timezone.utc) < expiry,'S2_APPROVAL_EXPIRED')


@dataclass(frozen=True)
class Profile:
    output: Path
    config: Config
    manifest: dict

    @classmethod
    def load(cls, output):
        output=Path(output).resolve()
        require(output.is_relative_to(BASE) and 'recovery01' not in output.parts,'S2_FRESH_NAMESPACE')
        require(subprocess.run(['git','check-ignore','--quiet','--',str(output)],cwd=ROOT).returncode==0,'S2_IGNORED')
        git_binding()
        manifest=read(output/'S2_EXECUTION_MANIFEST.json'); public=read(output/'public.json')
        index=manifest['index']
        require(type(index) is int and index==1 and manifest['cap']==CAP
                and manifest['scenario']==SCENARIOS[index] and manifest['namespace']=='S2_X06'
                and manifest['budget_before']==index-1 and manifest['budget_after']==index
                and manifest['setup_limit']==manifest['execution_limit']==1
                and manifest['retry_limit']==0,'S2_FINITE_SCOPE')
        require(public.get('fresh_s2') is True and not any(k in public for k in
                ('fresh_s1','x05_index','continuation_origin','seeded_fixture_origin')),'S2_NOT_S1_ALIAS')
        d=public['config']; c=Config(**{**d,'ports':tuple(d['ports']),
            'routes':tuple(tuple(v) for v in d['routes'])}).validate()
        require(c.profile=='laptop' and c.target==(5449,'7712738307604140070','g6_laptop')
                and manifest['fixture']==c.run_id and manifest['head']==HEAD
                and manifest['workspace']==str(ROOT) and manifest['source_hashes']==source_hashes(),'S2_SOURCE_FIXTURE')
        require(not (output/'S1_EXECUTION_MANIFEST.json').exists(),'S2_NO_S1_MANIFEST')
        require(manifest['authority_sha256']==sha(output/'authority.env') and manifest['budget_approval_sha256']==sha(
            BASE/'authorizations/USER_S2_BUDGET_APPROVAL_20261204.json'),'S2_PRIVATE_BUDGET_BINDING')
        if index>1:
            previous=read(BASE/'authorizations'/f's2-{index-1:02d}.verified.json')
            require(previous['reviewer']=='independent_setup_review' and previous['verdict']=='PASS'
                    and previous['index']==index-1 and manifest['previous_review_sha256']==sha(
                        BASE/'authorizations'/f's2-{index-1:02d}.verified.json')
                    and previous['result_sha256']==sha(Path(previous['output'])/'S2_RESULT.json')
                    and read(Path(previous['output'])/'S2_RESULT.json')['passed'] is True,'S2_PREVIOUS_NOT_PASS')
        return cls(output,c,manifest)

    def authority(self):
        from dotenv import dotenv_values
        from .provision import authority_parameters
        path=self.output/'authority.env'
        require(path.is_file() and not path.is_symlink(),'S2_PRIVATE_AUTHORITY')
        values=dotenv_values(path,interpolate=False)
        return values,authority_parameters(self.config,values['DATABASE_ADMIN_URL'],'postgres')

    def approval(self):
        o=self.output; gate=read(o/'SETUP_REVIEW_APPROVAL.json')
        require(gate['verdict']=='PASS' and gate['reviewer']=='independent_setup_review'
                and gate['fixture']==self.config.run_id and gate['index']==self.manifest['index']
                and gate['source_hashes']==source_hashes(),'S2_SETUP_REVIEW')
        fresh_window(gate)
        for name in ('S2_EXECUTION_MANIFEST.json','public.json','private_s1.json',
                     'REAL_FIXTURE_ADMISSION.json','CLEAN_SEEDED_ADMISSION.json','LEDGER_OBSERVER_OWNERSHIP.json'):
            require(gate['files'][name]==sha(o/name),'S2_SETUP_BINDING:'+name)
        allocation=read(BASE/'authorizations'/f's2-{self.manifest["index"]:02d}.allocation.once.json')
        require(allocation==dict(fixture=self.config.run_id,output=str(o),index=self.manifest['index'],
                cap=CAP,manifest_sha256=sha(o/'S2_EXECUTION_MANIFEST.json')),'S2_ALLOCATION_BINDING')
        return gate

    def consume(self):
        gate=self.approval();o=self.output;directory=BASE/'authorizations'
        require(not any((o/n).exists() for n in ('setup_intent.json','SETUP_CONSUMED.json')),'S2_SETUP_REPLAY')
        identity=str(UUID(gate['authorization_id']))
        binding=dict(fixture=self.config.run_id,index=self.manifest['index'],output=str(o),
            authorization_id=identity,approval_sha256=sha(o/'SETUP_REVIEW_APPROVAL.json'),source_hashes=source_hashes())
        atomic_json(directory/f's2-{self.manifest["index"]:02d}.setup.once.json',binding)
        atomic_json(directory/(identity+'.once.json'),binding)
        atomic_json(o/'SETUP_CONSUMED.json',binding)
        return issue_dispatch(o)

    def validate_consumed(self):
        gate=self.approval(); identity=str(UUID(gate['authorization_id']));o=self.output
        expected=dict(fixture=self.config.run_id,index=self.manifest['index'],output=str(o),
            authorization_id=identity,approval_sha256=sha(o/'SETUP_REVIEW_APPROVAL.json'),source_hashes=source_hashes())
        require(read(o/'SETUP_CONSUMED.json')==read(BASE/'authorizations'/(identity+'.once.json'))
                ==read(BASE/'authorizations'/f's2-{self.manifest["index"]:02d}.setup.once.json')==expected,'S2_CONSUMED_BINDING')


def live_clean(p):
    from .admission import admit
    from .s1_scope import runtime_readonly
    from .s1_profile import same_admission
    from .s1_ledger_observer import assert_empty
    from psycopg import sql
    import psycopg
    o=p.output; secret=read(o/'private_s1.json');_,admin=p.authority()
    with psycopg.connect(**admin,options='-cdefault_transaction_read_only=on -cstatement_timeout=15000') as a, runtime_readonly(p.config,secret['runtime_password']) as r:
        same_admission(admit(p.config,a,r),read(o/'REAL_FIXTURE_ADMISSION.json'))
        expected=read(o/'CLEAN_SEEDED_ADMISSION.json')['seeded_digests']
        actual={name:list(r.execute(sql.SQL("SELECT count(*),md5(COALESCE(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) FROM {} t").format(
            sql.Identifier(p.config.schema,name))).fetchone()) for name in expected}
        require(len(expected)==39 and actual==expected,'S2_CLEAN_39_CONTENTS')
    require(not (o/'ledgers/S01.sqlite3').exists(),'S2_NO_DEVICE_ADOPTION')
    assert_empty(o/'ledgers/payment.sqlite3',read(o/'LEDGER_OBSERVER_OWNERSHIP.json'))


def execute(output):
    p=Profile.load(output)
    from .s1_process_guard import inventory,tail,path
    require(tail(sys.orig_argv,ROOT)[1:5]==['-m','tools.g6_business.s2_profile','execute','--output']
            and path(sys.orig_argv[6],ROOT)==path(p.output,ROOT),'S2_EXACT_SUPERVISOR_CLI')
    process_gate()
    known={'S2_EXECUTION_MANIFEST.json','public.json','authority.env','CLUSTER_BEFORE.json',
        'S1_PRESERVATION_BEFORE.json','PLAN_READINESS.json','PROVISION_REVIEW_APPROVAL.json',
        'provision_intent.json','private.json','provision_completed.json','seed_private.json',
        'private_s1.json','REAL_FIXTURE_ADMISSION.json','CLEAN_SEEDED_ADMISSION.json',
        'LEDGER_OBSERVER_OWNERSHIP.json','PROVISION_ADMISSION_COMPLETED.json','SETUP_REVIEW_APPROVAL.json',
        'grants','ledgers','inspections','barriers'}
    require({v.name for v in p.output.iterdir()}<=known,'S2_UNEXPECTED_PREBUSINESS_FILE')
    require(all(not any((p.output/n).iterdir()) for n in ('grants','inspections','barriers')),'S2_PREBUSINESS_REQUESTS')
    require({v.name for v in (p.output/'ledgers').iterdir()}=={'payment.sqlite3'},'S2_PREBUSINESS_LEDGER_SET')
    live_clean(p)
    token=p.consume()
    run(p.output,token)


def run(output,token):
    p=Profile.load(output);take_dispatch(output,token);p.validate_consumed()
    atomic_json(p.output/'setup_intent.json',dict(supervisor_pid=os.getpid(),fixture=p.config.run_id,
        source_hashes=source_hashes(),setup_attempts=1,retries=0))
    from .s2_x06 import X06Slice
    from .s1_failure import execute_with_lifecycle
    sliced=X06Slice(p.output,p.config)
    assertions=execute_with_lifecycle(sliced,sliced.execute_reviewed)
    atomic_json(p.output/'S2_RESULT.json',dict(passed=True,index=p.manifest['index'],
        assertions=assertions,source_hashes=source_hashes(),executed=1,retries=0))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('plan','provision','validate','execute'));parser.add_argument('--output',required=True)
    args=parser.parse_args()
    if args.stage in ('plan','provision'):globals()[args.stage](args.output)
    elif args.stage=='validate':Profile.load(args.output);print('S2 SOURCE BINDING PASS; no live execution')
    else:
        try:execute(args.output)
        except Exception as error:
            from .s1_failure import exception_info,failure_report
            failure_report(args.output,'SUPERVISOR_FAILURE',exception_info(error))
            raise
