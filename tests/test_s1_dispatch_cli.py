"""Actual -m supervisor regressions with exact-byte tooling and synthetic edges.

Only admission/runtime/launch are synthetic. Profile consumption, module loading,
dispatch, consumed validation and run's pre-launch writes are the actual sources.
The retained minimal source mirror is not a database fixture or live S1 success.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from uuid import uuid4

import pytest

from tools.g6_business import s1_dispatch, s1_execute
from tools.g6_business.adapter import Config, Denied

ROOT = Path(__file__).resolve().parents[1]
FILES = ('__init__.py', 'adapter.py', 's1_dispatch.py', 's1_profile.py', 's1_execute.py', 's1_recovery.py', 's1_process_guard.py', 's1_ledger_observer.py', 's1_foreign_probe.py')

# Subprocess-only dependency controls; no conditional test hook in tooling source.
SHIM = r'''
import json,os,socket,subprocess,sys,types
from pathlib import Path
root=Path(__file__).resolve().parent
def no_network(*a,**kw):raise AssertionError('SYNTHETIC_CONTROL_NETWORK_FORBIDDEN')
socket.socket.connect=no_network
socket.socket.connect_ex=no_network
socket.create_connection=no_network
def git_output(args,**kw):
    if args==['git','rev-parse','HEAD']:return ('1'*40).encode()
    if args==['git','branch','--show-current']:return b'wip/phase8b-b1b-transfer-20261119'
    if args==['git','diff','--cached','--name-only']:return b''
    raise AssertionError('UNEXPECTED_SUBPROCESS')
def git_run(args,**kw):
    if args[0]=='powershell':return types.SimpleNamespace(returncode=0,stdout=b'[]')
    assert args[:3]==['git','check-ignore','--quiet']
    return types.SimpleNamespace(returncode=0)
if not os.environ.get('NATIVE_PREFLIGHT'):
    subprocess.check_output=git_output
    subprocess.run=git_run
from tools.g6_business.adapter import atomic_json,Denied
vertical=types.ModuleType('tools.g6_business.s1_vertical')
vertical.read=lambda p:json.loads(Path(p).read_text(encoding='utf8'))
vertical.publish=atomic_json
sys.modules[vertical.__name__]=vertical
scope=types.ModuleType('tools.g6_business.s1_scope')
class ReadOnly:
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def execute(self,query,*a):
        self.query=query.as_string() if hasattr(query,'as_string') else str(query)
        assert self.query.startswith('SELECT count(*) FROM ') or self.query.startswith('SELECT count(*),md5(')
        return self
    def fetchone(self):
        if 'md5(' in self.query:
            return (3 if '"users"' in self.query else 10 if '"device_events"' in self.query else 0,
                'wrong-digest' if os.environ.get('CONTROL_MODE')=='wrong_live_digest' else 'synthetic-digest')
        return (3 if '"users"' in self.query else 10 if '"device_events"' in self.query else 0,)
scope.runtime_readonly=lambda *a:ReadOnly()
def launch(output,config):
    from tools.g6_business import s1_profile,s1_dispatch
    s1_profile.load_binding(output).validate_consumed()
    main=sys.modules['__main__']
    if os.environ.get('NATIVE_PREFLIGHT'):
        from tools.g6_business.s1_ledger_observer import ExclusiveFiles
        ownership=json.loads((Path(output)/'LEDGER_OBSERVER_OWNERSHIP.json').read_text())
        with ExclusiveFiles(Path(output)/'ledgers/payment.sqlite3') as locked:
            assert locked.facts==ownership['files']
    atomic_json(Path(output)/'CONTROLLED_BOUNDARY.json',dict(
        passed=True,main_name=main.__name__,
        same_issue=main.issue_dispatch is s1_dispatch.issue_dispatch,
        same_take=getattr(main,'take_dispatch',s1_dispatch.take_dispatch) is s1_dispatch.take_dispatch,
        canonical_registry_empty=not s1_dispatch._TOKENS,
        consumer_file=__import__('tools.g6_business.s1_execute',fromlist=['run']).run.__code__.co_filename,
        durable_validation=True,native_process_edge=bool(os.environ.get('NATIVE_PREFLIGHT')),
        source_handles_available_at_prebusiness_boundary=bool(os.environ.get('NATIVE_PREFLIGHT'))))
    if os.environ.get('CONTROL_MODE')=='fail_after_dispatch':
        raise Denied('CONTROLLED_POST_CONSUMPTION_FAILURE')
    raise SystemExit(0)  # Stop before Slice/child creation; not a live S1 result.
scope.launch_s1=launch
sys.modules[scope.__name__]=scope
from tools.g6_business import s1_execute
s1_execute.admit_fixture=lambda output:vertical.read(Path(output)/'REAL_FIXTURE_ADMISSION.json')
from tools.g6_business import s1_process_guard
if not os.environ.get('NATIVE_PREFLIGHT'):
    s1_process_guard.inventory=lambda *a:dict(survivors=[],synthetic_process_edge=True)
if os.environ.get('NATIVE_FIXTURE5'):
    from tools.g6_business import s1_foreign_probe
    from contextlib import nullcontext
    import psycopg
    import dotenv
    dotenv.dotenv_values=lambda *a,**k:dict(DATABASE_ADMIN_URL='synthetic',MIGRATION_DATABASE_URL='synthetic')
    provision=types.ModuleType('tools.g6_business.provision');provision.authority_parameters=lambda *a,**k:{}
    sys.modules[provision.__name__]=provision
    psycopg.connect=lambda **kw:nullcontext(object())
    def revalidate_synthetic(output,config,admin):
        assert json.loads((Path(output)/'FOREIGN_PROBE_ADMISSION.json').read_text())=={'synthetic':True}
    s1_foreign_probe.revalidate=revalidate_synthetic
if os.environ.get('CONTROL_MODE') in ('fail_second_publication','fail_third_publication'):
    from tools.g6_business import adapter
    original_atomic=adapter.atomic_json
    def failing_atomic(path,value):
        name=Path(path).name
        if ((os.environ['CONTROL_MODE']=='fail_second_publication' and name.startswith('recovery-') and name.endswith('.once.json'))
            or (os.environ['CONTROL_MODE']=='fail_third_publication' and name=='RECOVERY_CONSUMED.json')):
            raise Denied('CONTROLLED_RECOVERY_PUBLICATION_FAILURE')
        return original_atomic(path,value)
    adapter.atomic_json=failing_atomic
if os.environ.get('CONTROL_MODE')=='crash_before_take':
    def trace(frame,event,arg):
        if event=='call' and frame.f_code is s1_execute.run.__code__:
            atomic_json(root/'CRASH_BOUNDARY.json',dict(before_take=True,pid=os.getpid()))
            os._exit(77)
        return trace
    sys.settrace(trace)
'''


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def packet(path, value):
    path.write_text(json.dumps(value), encoding='utf8')


@pytest.fixture
def cli(tmp_path,native_fixture4=False,native_fixture5=False,native_fixture_index=None,native_cap11=False,native_cap12=False):
    assert not (native_cap11 and native_cap12)
    if native_fixture_index is not None:
        assert (native_fixture_index==12 if native_cap12 else 7<=native_fixture_index<=11 if native_cap11 else 6<=native_fixture_index<=10);native_fixture5=True
    package = tmp_path / 'tools/g6_business'
    package.mkdir(parents=True)
    (tmp_path / 'tools/__init__.py').write_text('', encoding='utf8')
    for name in FILES:
        shutil.copyfile(ROOT / 'tools/g6_business' / name, package / name)
        assert sha(package / name) == sha(ROOT / 'tools/g6_business' / name)
    packet(tmp_path / 'COPIED_SOURCE_SHA256.json', {n:sha(package/n) for n in FILES})
    (tmp_path / 'sitecustomize.py').write_text(SHIM, encoding='utf8')
    if native_fixture4 or native_fixture5:
        binary=tmp_path/'.venv/Scripts';binary.mkdir(parents=True)
        shutil.copyfile(ROOT/'.venv/Scripts/python.exe',binary/'python.exe')
        shutil.copyfile(ROOT/'.venv/pyvenv.cfg',tmp_path/'.venv/pyvenv.cfg')
        shutil.copyfile(ROOT/'.gitignore',tmp_path/'.gitignore')
    index=native_fixture_index or (5 if native_fixture5 else 4 if native_fixture4 else 3)
    limit=12 if native_cap12 else 11 if native_cap11 else 10 if native_fixture5 else 9
    order=10 if native_cap12 else index-1 if native_cap11 else index
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip() if native_fixture4 or native_fixture5 else '1'*40
    o = tmp_path / '.local/s1-laptop/synthetic'
    (o / 'ledgers').mkdir(parents=True)
    c = Config('abcdef123456', 'phase5_test_abcdef123456', 'g6r_abcdef123456',
               'g6_laptop', '7712738307604140070', (18765,18766,18767),
               ((18765,'GET','/health'),), profile='laptop')
    hashes = {str(p.relative_to(tmp_path)):sha(p) for p in sorted(package.glob('*.py'))}
    (o / 'authority.env').write_text('synthetic-not-used', encoding='utf8')
    packet(o / 'environment_profile.json', dict(profile='laptop',head=head,
        branch='wip/phase8b-b1b-transfer-20261119',workspace=str(tmp_path),
        authority_file=str(o/'authority.env'),source_hashes=hashes,fixture_index=index,fixture_limit=limit))
    packet(o/'public.json',dict(config=asdict(c),fresh_s1=True,**({'x05_index':order} if index>=6 else {})))
    packet(o/'private_s1.json',dict(runtime_password='synthetic-unused-runtime-password-32'))
    packet(o/'REAL_FIXTURE_ADMISSION.json',dict(synthetic=True,accepted=True))
    admission=dict(passed=True,profile='laptop',head=head,fixture=c.run_id,system_identifier=c.system_identifier)
    if native_fixture4 or native_fixture5:
        from tools.provision_database import columns_for
        admission['seeded_digests']={n:[{'users':3,'device_events':10}.get(n,0),'synthetic-digest'] for n in columns_for('0010_no_delivery_eligibility')}
    packet(o/'CLEAN_SEEDED_ADMISSION.json',admission)
    packet(o/'S1_EXECUTION_MANIFEST.json',dict(fixture_runid=c.run_id,budget_used_before=index-1,
        budget_used_after=index,fixture_limit=limit,source_hashes=hashes))
    if native_fixture4 or native_fixture5:
        directory=tmp_path/'.local/s1-laptop/authorizations';directory.mkdir()
        packet(directory/f'fixture{index}.provision.once.json',dict(output=str(o),fixture=c.run_id,budget_before=index-1,
            budget_after=index,manifest_sha256=sha(o/'S1_EXECUTION_MANIFEST.json')))
    gate=dict(verdict='PASS',head=head,profile='laptop',fixture_runid=c.run_id,
        output=str(o),source_hashes=hashes,authorization_id=str(uuid4()))
    for k,n in [('manifest_sha256','S1_EXECUTION_MANIFEST.json'),('admission_sha256','CLEAN_SEEDED_ADMISSION.json'),
                ('profile_sha256','environment_profile.json'),('public_sha256','public.json'),('private_sha256','private_s1.json')]:
        gate[k]=sha(o/n)
    if native_fixture4 or native_fixture5:
        from datetime import datetime,timedelta,timezone
        now=datetime.now(timezone.utc);gate.update(issued_at=now.isoformat(),not_after=(now+timedelta(seconds=600)).isoformat())
    import sqlite3
    from contextlib import closing
    if native_fixture4 or native_fixture5:
        from simulators.payment.main import Ledger
        Ledger(o/'ledgers/payment.sqlite3')
    else:
        with closing(sqlite3.connect(o/'ledgers/payment.sqlite3')) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE charges(id integer)')
            db.execute('CREATE TABLE callback_deliveries(id integer)')
            db.commit()
    from tools.g6_business.s1_ledger_observer import seal_new_clone
    ledger=o/'ledgers/payment.sqlite3'
    packet(o/'LEDGER_OBSERVER_OWNERSHIP.json',seal_new_clone(ledger,c.run_id,sha(ledger),'0'*64,official_creation=native_fixture4 or native_fixture5))
    gate['ledger_ownership_sha256']=sha(o/'LEDGER_OBSERVER_OWNERSHIP.json')
    if native_fixture5:
        extension=tmp_path/'.local/s1-laptop/authorizations'/('S1_BUDGET_EXTENSION_FINAL12_20261204.json' if native_cap12 else 'S1_BUDGET_EXTENSION_DATASHAPE_20261202.json' if native_cap11 else 'S1_BUDGET_EXTENSION_20261202.json')
        packet(extension,dict(verdict='PASS',used_before=11 if native_cap12 else 6 if native_cap11 else 4,limit=limit,remaining_required_fixtures=1 if native_cap12 else 5 if native_cap11 else 6))
        manifest=json.loads((o/'S1_EXECUTION_MANIFEST.json').read_text());manifest['budget_extension_sha256']=sha(extension);packet(o/'S1_EXECUTION_MANIFEST.json',manifest)
        packet(o/'FOREIGN_PROBE_ADMISSION.json',dict(synthetic=True))
        gate.update(foreign_probe_sha256=sha(o/'FOREIGN_PROBE_ADMISSION.json'),manifest_sha256=sha(o/'S1_EXECUTION_MANIFEST.json'))
        alloc=tmp_path/f'.local/s1-laptop/authorizations/fixture{index}.provision.once.json';value=json.loads(alloc.read_text());value['manifest_sha256']=sha(o/'S1_EXECUTION_MANIFEST.json');packet(alloc,value)

    if index>=6:
        previous_output=tmp_path/('.local/s1-laptop/fixture11-20261202-d6d1415eaa4d' if native_cap12 else '.local/s1-laptop/previous');previous_output.mkdir()
        manifest=json.loads((o/'S1_EXECUTION_MANIFEST.json').read_text());manifest.update(x05_index=order,scenario='S1_X05_'+str(order))
        if native_cap12:
            packet(previous_output/'PRIMARY_FAILURE.json',dict(type='Denied',code='X05_POSITIVE_IDEM_BINDING',synthetic=True))
            packet(previous_output/'portable_setup_authorization_consumed.json',dict(synthetic=True))
            replacement=tmp_path/'.local/s1-laptop/authorizations/S1_FINAL12_REPLACEMENT_20261204.json'
            packet(replacement,dict(verdict='APPROVED_REPLACEMENT_NOT_PASS',reviewer='independent_setup_review',failed_index=11,allocation_index=12,x05_index=10,failed_status='FAILED',failed_output=str(previous_output),primary_failure_sha256=sha(previous_output/'PRIMARY_FAILURE.json'),consumed_sha256=sha(previous_output/'portable_setup_authorization_consumed.json')))
            manifest['replacement_review_sha256']=sha(replacement)
        elif native_cap11 and index==7:
            packet(previous_output/'PRIMARY_FAILURE.json',dict(type='TypeError',synthetic=True))
            packet(previous_output/'portable_setup_authorization_consumed.json',dict(synthetic=True))
            replacement=tmp_path/'.local/s1-laptop/authorizations/S1_DATASHAPE_REPLACEMENT_20261202.json'
            packet(replacement,dict(verdict='APPROVED_REPLACEMENT_NOT_PASS',failed_index=6,allocation_index=7,x05_index=6,failed_status='FAILED',failed_output=str(previous_output),primary_failure_sha256=sha(previous_output/'PRIMARY_FAILURE.json'),consumed_sha256=sha(previous_output/'portable_setup_authorization_consumed.json')))
            manifest['replacement_review_sha256']=sha(replacement)
        else:
            packet(previous_output/'S1_VERTICAL_RESULT.json',dict(passed=True))
            previous=tmp_path/f'.local/s1-laptop/authorizations/fixture{index-1}.verified.json'
            packet(previous,dict(verdict='PASS',index=index-1,reviewer='independent_setup_review',output=str(previous_output),result_sha256=sha(previous_output/'S1_VERTICAL_RESULT.json')))
            manifest['previous_review_sha256']=sha(previous)
        packet(o/'S1_EXECUTION_MANIFEST.json',manifest)
        gate['manifest_sha256']=sha(o/'S1_EXECUTION_MANIFEST.json')
        alloc=tmp_path/f'.local/s1-laptop/authorizations/fixture{index}.provision.once.json';value=json.loads(alloc.read_text());value['manifest_sha256']=gate['manifest_sha256'];packet(alloc,value)
    packet(o/'SETUP_REVIEW_APPROVAL.json',gate)
    env = {k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    env.update(PYTHONPATH=str(tmp_path),PYTHON_DOTENV_DISABLED='1',PYTHONIOENCODING='utf8')
    if native_fixture4 or native_fixture5:
        env.update(NATIVE_PREFLIGHT='1',NATIVE_FIXTURE5='1' if native_fixture5 else '',PATH=os.environ['PATH'],GIT_DIR=str(ROOT/'.git'),GIT_WORK_TREE=str(tmp_path),
            GIT_OPTIONAL_LOCKS='0',PYTHONPATH=str(tmp_path)+os.pathsep+str(ROOT/'.venv/Lib/site-packages'))
    calls=[]
    def invoke(mode='normal',direct=False,code=None):
        args = (['-c',code] if code else ['-m','tools.g6_business.s1_execute' if direct else 'tools.g6_business.s1_profile',
                'run' if direct else 'execute','--output',str(o)])
        command=[str(tmp_path/'.venv/Scripts/python.exe') if native_fixture4 or native_fixture5 else sys.executable,'-B',*args]
        p=subprocess.run(command,cwd=tmp_path,env={**env,'CONTROL_MODE':mode},capture_output=True,timeout=25)
        i=len(calls);calls.append(p.returncode)
        (tmp_path/f'cli_{i}.stdout').write_bytes(p.stdout)
        (tmp_path/f'cli_{i}.stderr').write_bytes(p.stderr)
        packet(tmp_path/f'cli_{i}.result.json',dict(command=command,exit=p.returncode,mode=mode,pid_evidence='OS subprocess'))
        return p
    return tmp_path,o,invoke


def test_actual_module_cli_reaches_boundary_and_refuses_replay(cli):
    root,o,invoke=cli
    p=invoke()
    assert p.returncode==0,p.stderr.decode(errors='replace')
    b=json.loads((o/'CONTROLLED_BOUNDARY.json').read_text())
    assert b['passed'] and b['same_issue'] and b['same_take'] and b['canonical_registry_empty']
    assert b['main_name']=='__main__' and b['durable_validation']
    assert Path(b['consumer_file'])==root/'tools/g6_business/s1_execute.py'
    assert (o/'setup_intent.json').exists() and (o/'source_execution.json').exists()
    old={p:p.read_bytes() for p in [o/'portable_setup_authorization_consumed.json',* (root/'.local/s1-laptop/authorizations').glob('*.json')]}
    p=invoke()
    assert p.returncode!=0 and b'NO_SETUP_REPLAY' in p.stderr
    assert all(p.read_bytes()==raw for p,raw in old.items())


def test_actual_cli_crash_after_consumption_restart_loses_token(cli):
    root,o,invoke=cli
    p=invoke('crash_before_take')
    assert p.returncode==77 and (root/'CRASH_BOUNDARY.json').exists()
    assert (o/'portable_setup_authorization_consumed.json').exists()
    assert not (o/'setup_intent.json').exists() and not (o/'CONTROLLED_BOUNDARY.json').exists()
    before=(o/'portable_setup_authorization_consumed.json').read_bytes()
    direct=invoke(direct=True)
    assert direct.returncode==1
    assert json.loads((o/'failure-run.json').read_text())['code']=='NEW_IN_PROCESS_SETUP_DISPATCH'
    replay=invoke()
    assert replay.returncode!=0 and b'NO_SETUP_REPLAY' in replay.stderr
    assert (o/'portable_setup_authorization_consumed.json').read_bytes()==before
    assert not (o/'CONTROLLED_BOUNDARY.json').exists()


def test_actual_cli_post_consumption_failure_preserves_markers(cli):
    root,o,invoke=cli
    p=invoke('fail_after_dispatch')
    assert p.returncode!=0 and b'CONTROLLED_POST_CONSUMPTION_FAILURE' in p.stderr
    assert (o/'portable_setup_authorization_consumed.json').exists()
    assert (o/'setup_intent.json').exists()
    assert not (o/'setup_complete.json').exists()
    p=invoke()
    assert p.returncode!=0 and b'NO_SETUP_REPLAY' in p.stderr


def test_direct_module_cannot_mint_or_bypass_durable_authority(cli):
    root,o,invoke=cli
    direct=invoke(direct=True)
    assert direct.returncode==1
    assert json.loads((o/'failure-run.json').read_text())['code']=='NEW_IN_PROCESS_SETUP_DISPATCH'
    code=('from pathlib import Path;from tools.g6_business.s1_dispatch import issue_dispatch;'
          'from tools.g6_business.s1_execute import run;'
          f'o=Path({str(o)!r});run(o,_laptop_dispatch=issue_dispatch(o))')
    forged=invoke(code=code)
    assert forged.returncode!=0 and b'FileNotFoundError' in forged.stderr
    assert not (o/'portable_setup_authorization_consumed.json').exists()
    assert not (o/'setup_intent.json').exists() and not (o/'CONTROLLED_BOUNDARY.json').exists()


def test_token_single_use_under_competing_consumers(tmp_path):
    token=s1_dispatch.issue_dispatch(tmp_path)
    def take(_):
        try:s1_dispatch.take_dispatch(tmp_path,token);return True
        except Denied:return False
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(take,range(8)))
    assert results.count(True)==1


@pytest.mark.parametrize('mode',['missing','wrong','output','source'])
def test_dispatch_rejects_invalid_and_changed_bindings(tmp_path,monkeypatch,mode):
    token=s1_dispatch.issue_dispatch(tmp_path)
    target=tmp_path
    if mode=='missing':value=None
    elif mode=='wrong':value=object()
    else:value=token
    if mode=='output':target=tmp_path/'other'
    if mode=='source':monkeypatch.setattr(s1_execute,'source_hashes',lambda:{'changed':'1'*64})
    with pytest.raises(Denied,match='NEW_IN_PROCESS_SETUP_DISPATCH'):
        s1_dispatch.take_dispatch(target,value)
    if mode in ('output','source'):
        monkeypatch.undo()
        with pytest.raises(Denied,match='NEW_IN_PROCESS_SETUP_DISPATCH'):
            s1_dispatch.take_dispatch(tmp_path,token)
    else:s1_dispatch.take_dispatch(tmp_path,token)
