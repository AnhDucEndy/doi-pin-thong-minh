"""One fixture3 pre-setup dispatch recovery; no generic retry or provisioning.

Original files stay sealed. This additive attempt has its own source profile,
finite independently reviewed approval and distinct durable one-use records.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import UUID

from .adapter import require, atomic_json
from .s1_profile import Profile, ROOT, sha
from .s1_dispatch import issue_dispatch

FIXTURE = '3492520f14a0'
ORIGINAL = Path('.local/s1-laptop/fixture3-20261130-' + FIXTURE)
ATTEMPT = ORIGINAL / 'recovery01'
REPAIR = Path('.local/g6-laptop/s1_cli_dispatch_repair_20261130_01')
MAX_WINDOW_SECONDS = 600


def read(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def utc(value):
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(d.tzinfo is not None, 'RECOVERY_AWARE_TIME')
    return d


def failure_binding():
    original=ROOT/ORIGINAL
    return dict(failed_command=['.venv/Scripts/python.exe','-B','-m',
        'tools.g6_business.s1_profile','execute','--output',ORIGINAL.as_posix()],
        failed_exit=1,failure_boundary='PRE_SETUP_NEW_IN_PROCESS_SETUP_DISPATCH',
        traceback_sha256=sha(original/'supervisor.log'),
        post_failure_sha256=sha(original/'ATTEMPT_FINAL_READONLY.json'))


def source_binding(output):
    """Optional one additive, independently reviewed binding; no old-file edits."""
    from .s1_execute import source_hashes
    record=output/'SOURCE_REBINDING.json'
    if not record.exists():return None
    b=read(record);prior=read(output/'environment_profile.json')['source_hashes']
    previous=ROOT/'.local/g6-laptop/s1_fixture3_recovery_20261130_01'
    require(b['kind']=='FIXTURE3_PROCESS_GUARD_REBIND01' and b['verdict']=='PASS'
        and b['fixture']==FIXTURE and b['source_before']==prior==read(previous/'source_final.json')
        and b['source_after']==source_hashes(), 'RECOVERY_SOURCE_REBINDING')
    for name in ('environment_profile.json','recovery_request.json','historical_bindings.json','S1_EXECUTION_MANIFEST.json'):
        require(b['sealed_files'][name]==sha(output/name),'RECOVERY_REBIND_SEALED:'+name)
    for name in ('live_admission.log','live_admission_exit.txt','PROCESS_GUARD_MATCHING_COMMAND_DIAGNOSTIC.json'):
        require(b['prior_failure'][name]==sha(previous/name),'RECOVERY_REBIND_FAILURE:'+name)
    require((previous/'live_admission_exit.txt').read_text().strip()=='1'
        and 'RECOVERY_SURVIVING_PROCESS' in (previous/'live_admission.log').read_text(encoding='utf8'),
        'RECOVERY_REBIND_EXACT_FAILURE')
    evidence=ROOT/'.local/g6-laptop/s1_windows_process_guard_20261130_01'
    for name in ('source_final.json','results_final.xml','exit_final.txt','INDEPENDENT_TOOLING_REVIEW.md'):
        require(b['review_evidence'][name]==sha(evidence/name),'RECOVERY_REBIND_REVIEW:'+name)
    require(read(evidence/'source_final.json')==source_hashes()
        and (evidence/'exit_final.txt').read_text().strip()=='0','RECOVERY_REBIND_TEST_SOURCE')
    return prior


def historical(output):
    original = ROOT / ORIGINAL
    seals = read(output / 'historical_bindings.json')
    expected = read(ROOT / REPAIR / 'fixture_artifacts_before.json')
    require(seals['files'] == expected, 'RECOVERY_ORIGINAL_SEAL')
    require(set(expected) >= {'environment_profile.json', 'S1_EXECUTION_MANIFEST.json',
        'SETUP_REVIEW_APPROVAL.json', 'portable_setup_authorization_consumed.json',
        'supervisor.log', 'supervisor_exit.txt', 'ATTEMPT_FINAL_READONLY.json',
        'cluster_after_provision.json'}, 'RECOVERY_REQUIRED_HISTORY')
    for name, digest in expected.items():
        path = (original / name).resolve()
        require(path.is_relative_to(original.resolve()) and path.is_file()
            and sha(path) == digest, 'RECOVERY_HISTORY_BYTES:' + name)
    files = {str(p.relative_to(original)) for p in original.rglob('*')
        if p.is_file() and not p.is_relative_to(output)}
    require(files == set(expected), 'RECOVERY_UNEXPLAINED_ORIGINAL_FILE')
    dirs={'grants','inspections','ledgers'}
    dirs.update(str(parent) for n in expected for parent in Path(n).parents if str(parent)!='.')
    require(all(str(p.relative_to(original)) in dirs and not p.is_symlink()
        for p in original.rglob('*') if p.is_dir() and not p.is_relative_to(output)),
        'RECOVERY_UNEXPLAINED_ORIGINAL_DIRECTORY')
    old = read(original / 'environment_profile.json')
    manifest = read(original / 'S1_EXECUTION_MANIFEST.json')
    gate = read(original / 'SETUP_REVIEW_APPROVAL.json')
    consumed = read(original / 'portable_setup_authorization_consumed.json')
    source = read(ROOT / REPAIR / 'source_before_repair.json')
    require(old['source_hashes'] == manifest['source_hashes'] == gate['source_hashes']
        == consumed['source_hashes'] == source, 'RECOVERY_HISTORICAL_SOURCE_CHAIN')
    require(old['head'] == gate['head'] == consumed['head'] and gate['output'] == str(original.resolve())
        and gate['fixture_runid'] == FIXTURE and gate['profile'] == 'laptop'
        and gate['verdict'] == 'PASS', 'RECOVERY_OLD_APPROVAL')
    for key, name in [('manifest_sha256','S1_EXECUTION_MANIFEST.json'),
        ('admission_sha256','CLEAN_SEEDED_ADMISSION.json'),('profile_sha256','environment_profile.json'),
        ('public_sha256','public.json'),('private_sha256','private_s1.json')]:
        require(gate[key] == sha(original/name), 'RECOVERY_OLD_BINDING:' + key)
    identifier = str(UUID(gate['authorization_id']))
    require(consumed == dict(authorization_id=identifier,source_hashes=source,
        head=old['head'],profile_sha256=sha(original/'environment_profile.json')), 'RECOVERY_OLD_CONSUMED')
    directory = ROOT / '.local/s1-laptop/authorizations'
    expected_globals = {
        identifier+'.once.json': dict(output=str(original.resolve()),profile='laptop',head=old['head'],
            fixture=FIXTURE,approval_sha256=sha(original/'SETUP_REVIEW_APPROVAL.json')),
        'fixture3.once.json': dict(output=str(original.resolve()),head=old['head'],fixture=FIXTURE,
            authorization_id=identifier,budget_used_before=2,budget_used_after=3),
        'fixture3.provision.once.json': dict(output=str(original.resolve()),fixture=FIXTURE,
            budget_before=2,budget_after=3,manifest_sha256=sha(original/'S1_EXECUTION_MANIFEST.json'))}
    require(set(seals['global_files']) == set(expected_globals), 'RECOVERY_GLOBAL_SET')
    for name, value in expected_globals.items():
        require(read(directory/name) == value and sha(directory/name) == seals['global_files'][name],
            'RECOVERY_GLOBAL_HISTORY:' + name)
    require((original/'supervisor_exit.txt').read_text().strip() == '1', 'RECOVERY_EXIT1')
    trace = (original/'supervisor.log').read_text(encoding='utf8')
    require('NEW_IN_PROCESS_SETUP_DISPATCH' in trace and 'take_dispatch' in trace
        and 's1_profile.py' in trace and 's1_execute.py' in trace, 'RECOVERY_EXACT_FAILURE')
    post = read(original/'ATTEMPT_FINAL_READONLY.json')
    require(post['refusal']=='NEW_IN_PROCESS_SETUP_DISPATCH' and post['all39_counts_unchanged']
        and not any(post['markers'][n] for n in ('setup_intent.json','source_execution.json',
            'setup_complete.json','race_authorization_consumed.json')),
        'RECOVERY_POST_FAILURE_BOUNDARY')
    return gate


@dataclass(frozen=True)
class Recovery(Profile):
    @classmethod
    def load(cls, output):
        from .s1_execute import source_hashes
        output = Path(output).resolve()
        require(output == (ROOT/ATTEMPT).resolve(), 'RECOVERY_FIXED_OUTPUT')
        bound_source=source_binding(output)
        p = Profile.load(output,_expected_source=bound_source)
        require(p.config.run_id==FIXTURE and p.config.schema=='phase5_test_'+FIXTURE
            and p.config.role=='g6r_'+FIXTURE, 'RECOVERY_FIXED_FIXTURE')
        old = historical(output)
        request = read(output/'recovery_request.json')
        require(request == dict(kind='FIXTURE3_PRE_SETUP_DISPATCH_RECOVERY01',fixture=FIXTURE,
            old_authorization_id=old['authorization_id'],historical_sha256=sha(output/'historical_bindings.json'),
            manifest_sha256=sha(output/'S1_EXECUTION_MANIFEST.json'),
            source_hashes=source_hashes() if bound_source is None else bound_source,head=p.head,max_attempts=1,max_business_setups=1,
            race_limit=1,retry_limit=0,**failure_binding()), 'RECOVERY_REQUEST_BINDING')
        require(read(output/'public.json') == read(ROOT/ORIGINAL/'public.json')
            and sha(output/'private_s1.json')==sha(ROOT/ORIGINAL/'private_s1.json')
            and sha(output/'authority.env')==sha(ROOT/ORIGINAL/'authority.env'), 'RECOVERY_CONFIG_CHAIN')
        return cls(p.output,p.config,p.head,p.authority_file,p.manifest)

    def approval(self):
        from .s1_execute import source_hashes
        gate = read(self.output/'RECOVERY_APPROVAL.json')
        identifier = str(UUID(gate['authorization_id']))
        old = read(ROOT/ORIGINAL/'SETUP_REVIEW_APPROVAL.json')
        require(identifier != old['authorization_id'] and gate['verdict']=='PASS'
            and gate['fixture']==FIXTURE and gate['output']==str(self.output)
            and gate['source_hashes']==source_hashes(), 'RECOVERY_NEW_APPROVAL')
        for key,name in [('request_sha256','recovery_request.json'),('history_sha256','historical_bindings.json'),
            ('live_sha256','LIVE_RECOVERY_ADMISSION.json'),('profile_sha256','environment_profile.json')]:
            require(gate[key]==sha(self.output/name), 'RECOVERY_APPROVAL_BINDING:' + key)
        if (self.output/'SOURCE_REBINDING.json').exists():
            require(gate['source_rebinding_sha256']==sha(self.output/'SOURCE_REBINDING.json'), 'RECOVERY_APPROVAL_REBIND')
        require(gate['ledger_ownership_sha256']==sha(self.output/'LEDGER_OBSERVER_OWNERSHIP.json'),
            'RECOVERY_APPROVAL_LEDGER_OWNERSHIP')
        issued,expires = utc(gate['issued_at']),utc(gate['not_after'])
        require(0 < (expires-issued).total_seconds() <= MAX_WINDOW_SECONDS
            and issued <= datetime.now(timezone.utc) < expires, 'RECOVERY_APPROVAL_EXPIRED')
        require(read(self.output/'LIVE_RECOVERY_ADMISSION.json')['passed'] is True, 'RECOVERY_LIVE_PASS')
        return gate

    def records(self):
        gate = self.approval()
        return dict(output=str(self.output),fixture=FIXTURE,authorization_id=gate['authorization_id'],
            old_authorization_id=read(self.output/'recovery_request.json')['old_authorization_id'],
            approval_sha256=sha(self.output/'RECOVERY_APPROVAL.json'),
            request_sha256=sha(self.output/'recovery_request.json'))

    def consume_setup(self):
        value = self.records()
        require(not any((self.output/n).exists() for n in ('RECOVERY_CONSUMED.json','setup_intent.json')),
            'RECOVERY_NO_REPLAY')
        directory = ROOT/'.local/s1-laptop/authorizations'
        atomic_json(directory/'fixture3.pre_setup_recovery01.once.json',value)
        atomic_json(directory/('recovery-'+value['authorization_id']+'.once.json'),value)
        atomic_json(self.output/'RECOVERY_CONSUMED.json',value)
        return issue_dispatch(self.output)

    def validate_consumed(self):
        value = self.records()
        directory = ROOT/'.local/s1-laptop/authorizations'
        require(all(read(p)==value for p in (self.output/'RECOVERY_CONSUMED.json',
            directory/'fixture3.pre_setup_recovery01.once.json',
            directory/('recovery-'+value['authorization_id']+'.once.json'))), 'RECOVERY_CONSUMED_BINDING')


def process_inventory():
    import sys
    from .s1_process_guard import inventory,tail,path
    argv=sys.orig_argv
    require(tail(argv,ROOT)[1:3]==['-m','tools.g6_business.s1_recovery']
        and argv[4] in ('admit','execute') and path(argv[6],ROOT)==path(ROOT/ATTEMPT,ROOT),
        'RECOVERY_INTENDED_COMMAND')
    return inventory(ROOT,argv)['survivors']


def live(output):
    from .s1_execute import admit_fixture
    from .s1_profile import same_admission,empty_mock_ledger
    from .s1_scope import runtime_readonly
    from psycopg import sql
    p = Recovery.load(output)
    require(not any((p.output/n).exists() for n in ('setup_intent.json','source_execution.json',
        'RECOVERY_CONSUMED.json')), 'RECOVERY_PARTIAL_EXECUTION')
    require(not (ROOT/'.local/s1-laptop/authorizations/fixture3.pre_setup_recovery01.once.json').exists(),
        'RECOVERY_ALREADY_CLAIMED')
    require(not process_inventory(), 'RECOVERY_SURVIVING_PROCESS')
    from .s1_ledger_observer import ownership
    ledger_record=read(p.output/'LEDGER_OBSERVER_OWNERSHIP.json')
    ledger_names=ownership(ledger_record,p.output/'ledgers/payment.sqlite3')
    require(ledger_record['fixture']==p.config.run_id,'RECOVERY_LEDGER_FIXTURE')
    allowed={'historical_bindings.json','public.json','private_s1.json','authority.env',
        'REAL_FIXTURE_ADMISSION.json','ledgers/payment.sqlite3','environment_profile.json',
        'S1_EXECUTION_MANIFEST.json','recovery_request.json','LIVE_RECOVERY_ADMISSION.json',
        'RECOVERY_APPROVAL.json','SOURCE_REBINDING.json','LEDGER_OBSERVER_OWNERSHIP.json'} | ledger_names
    require(all(pth.relative_to(p.output).as_posix() in allowed and not pth.is_symlink()
        for pth in p.output.rglob('*') if pth.is_file()), 'RECOVERY_UNEXPLAINED_ATTEMPT_FILE')
    require(all(pth.relative_to(p.output).as_posix() in ('grants','inspections','ledgers')
        and not pth.is_symlink() for pth in p.output.rglob('*') if pth.is_dir()),
        'RECOVERY_UNEXPLAINED_ATTEMPT_DIRECTORY')
    admission = admit_fixture(p.output)
    same_admission(admission,read(ROOT/ORIGINAL/'REAL_FIXTURE_ADMISSION.json'))
    expected = read(ROOT/ORIGINAL/'cluster_after_provision.json')['data'][p.config.schema]
    actual = {}
    with runtime_readonly(p.config,read(p.output/'private_s1.json')['runtime_password']) as db:
        for table in expected:
            actual[table] = list(db.execute(sql.SQL("SELECT count(*),md5(COALESCE(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) FROM {} t").format(sql.Identifier(p.config.schema,table))).fetchone())
    require(actual==expected, 'RECOVERY_FULL_SEEDED_CONTENT')
    ledger_observation=empty_mock_ledger(p.output)
    require(not (p.output/'ledgers/S01.sqlite3').exists(), 'RECOVERY_DEVICE_LEDGER')
    for directory in ('grants','inspections'):
        require(not any((p.output/directory).iterdir()), 'RECOVERY_PARTIAL_'+directory)
    import ctypes
    class Memory(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','pt','pa','vt','va','ext')]
    memory=Memory();memory.length=ctypes.sizeof(memory)
    require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
        and memory.available>2*1024**3 and shutil.disk_usage(ROOT).free>2*1024**3,
        'RECOVERY_RESOURCE_BUDGET')
    return dict(passed=True,identity=admission['identity'],runtime=admission['runtime'],
        seeded_digests=actual,checked_at=datetime.now(timezone.utc).isoformat(),
        ledger_ownership_sha256=sha(p.output/'LEDGER_OBSERVER_OWNERSHIP.json'),
        ledger_observation=ledger_observation)


def prepare():
    """Additive files only; no approval, DB, provision or setup effects."""
    from .s1_execute import source_hashes
    original=ROOT/ORIGINAL;output=ROOT/ATTEMPT
    require(not output.exists(), 'RECOVERY_NO_PREPARE_RETRY')
    output.mkdir()
    seals = read(ROOT/REPAIR/'fixture_artifacts_before.json')
    old = read(original/'SETUP_REVIEW_APPROVAL.json')
    names=['fixture3.once.json','fixture3.provision.once.json',old['authorization_id']+'.once.json']
    atomic_json(output/'historical_bindings.json',dict(files=seals,global_files={n:sha(ROOT/'.local/s1-laptop/authorizations'/n) for n in names}))
    historical(output)
    for n in ('public.json','private_s1.json','authority.env','REAL_FIXTURE_ADMISSION.json'):
        shutil.copyfile(original/n,output/n)
    for d in ('grants','inspections','ledgers'):(output/d).mkdir()
    shutil.copyfile(original/'ledgers/payment.sqlite3',output/'ledgers/payment.sqlite3')
    # Ownership is separately issued by the trusted creator/reviewer and bound
    # by the approval. Preparation must not self-adopt existing WAL/SHM.
    profile=read(original/'environment_profile.json')
    profile.update(source_hashes=source_hashes(),authority_file=str((output/'authority.env').relative_to(ROOT)))
    atomic_json(output/'environment_profile.json',profile)
    manifest=read(original/'S1_EXECUTION_MANIFEST.json')
    manifest.update(source_hashes=source_hashes(),recovery_of_sha256=sha(original/'S1_EXECUTION_MANIFEST.json'))
    atomic_json(output/'S1_EXECUTION_MANIFEST.json',manifest)
    atomic_json(output/'recovery_request.json',dict(kind='FIXTURE3_PRE_SETUP_DISPATCH_RECOVERY01',fixture=FIXTURE,
        old_authorization_id=old['authorization_id'],historical_sha256=sha(output/'historical_bindings.json'),
        manifest_sha256=sha(output/'S1_EXECUTION_MANIFEST.json'),
        source_hashes=source_hashes(),head=profile['head'],max_attempts=1,max_business_setups=1,
        race_limit=1,retry_limit=0,**failure_binding()))
    Recovery.load(output)


def execute(output):
    from .s1_execute import run
    p=Recovery.load(output)
    p.approval()
    live(output)  # Fresh complete revalidation immediately before consumption.
    token=p.consume_setup()
    run(p.output,_laptop_dispatch=token)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('prepare','admit','execute'))
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    require(Path(args.output).resolve()==(ROOT/ATTEMPT).resolve(), 'RECOVERY_FIXED_OUTPUT')
    if args.stage=='prepare':prepare()
    elif args.stage=='admit':atomic_json(Path(args.output)/'LIVE_RECOVERY_ADMISSION.json',live(Path(args.output)))
    else:execute(args.output)
