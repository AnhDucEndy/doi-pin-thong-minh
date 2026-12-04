"""Standalone native -m/venv/CIM/WAL controls, no real PostgreSQL fixture.

Run as a script AFTER focused pytest exits. Admission/business edges are
synthetic in a retained exact-source mirror; durable/ephemeral dispatch is real.
There is no test-mode bypass in the actual S2 entrypoint.
"""
from pathlib import Path
from dataclasses import asdict
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import hashlib,json,os,shutil,subprocess,sys,sqlite3

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'services/backend')]
from tools.g6_business.adapter import Config

SHIM=r'''
import sys,os,socket,json
from pathlib import Path
root=Path(__file__).resolve().parent
def no_network(*a,**kw):raise AssertionError('CONTROL_NETWORK_FORBIDDEN')
socket.socket.connect=no_network;socket.socket.connect_ex=no_network;socket.create_connection=no_network
import tools.g6_business.s2_profile as profile
import types
provider=types.ModuleType('tools.g6_business.s1_execute')
provider.source_hashes=profile.source_hashes
sys.modules[provider.__name__]=provider
from tools.g6_business.adapter import atomic_json
from tools.g6_business import s1_dispatch
consumer=types.ModuleType('tools.g6_business.s2_x06')
class Boundary:
 def __init__(self,output,config):
  profile.Profile.load(output).validate_consumed()
  assert not s1_dispatch._TOKENS
  atomic_json(Path(output)/'CONTROLLED_BOUNDARY.json',dict(passed=True,consumer='actual s2_profile.run',
   registry_empty_after_take=True,same_issue=sys.modules['__main__'].issue_dispatch is s1_dispatch.issue_dispatch,
   same_take=sys.modules['__main__'].take_dispatch is s1_dispatch.take_dispatch,
   native_venv_cim=True,business_started=False))
  raise SystemExit(0)
consumer.X06Slice=Boundary;sys.modules[consumer.__name__]=consumer
def trace(frame,event,arg):
 if event=='call' and frame.f_code.co_filename==str(root/'tools/g6_business/s2_profile.py') and frame.f_code.co_name=='run' and os.environ.get('CONTROL_CRASH_BEFORE_TAKE'):
  atomic_json(root/'CRASH_BEFORE_TAKE.json',dict(control=True,pid=os.getpid(),business_started=False))
  os._exit(77)
 if event=='call' and frame.f_code.co_filename==str(root/'tools/g6_business/s2_profile.py') and frame.f_code.co_name=='execute':
  namespace=frame.f_globals;original=namespace['process_gate']
  def process():
   proof=original();atomic_json(root/('NATIVE_'+str(os.getpid())+'.json'),proof);return proof
  namespace['process_gate']=process
  def clean(p):
   from tools.g6_business.s1_ledger_observer import assert_empty
   assert_empty(p.output/'ledgers/payment.sqlite3',json.loads((p.output/'LEDGER_OBSERVER_OWNERSHIP.json').read_text()))
   atomic_json(root/('NATIVE_WAL_'+str(os.getpid())+'.json'),dict(checked=True,sqlite_source_engine_opened=False))
  namespace['live_clean']=clean
 return trace
sys.settrace(trace)
'''


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def packet(path,value):path.write_text(json.dumps(value),encoding='utf8')


def mirror(out):
    root=out/'source';package=root/'tools/g6_business';package.mkdir(parents=True)
    files=['tools/g6_business/'+n for n in ('__init__.py','adapter.py','s1_dispatch.py','s1_process_guard.py','s1_ledger_observer.py','s1_failure.py','s2_profile.py')]
    files+=['tools/provision_database.py','services/backend/alembic.ini','doi-pin-giai-doan-2/database/schema.sql',
        'doi-pin-giai-doan-2/contracts/demo-config.approved.yaml','doi-pin-giai-doan-2/contracts/openapi.yaml',
        'doi-pin-giai-doan-2/handoff/decisions.approved.json','docs/implementation-contracts/P8-REF-0.1/freeze_manifest.json',
        '.local/g6-laptop/fixture3_20261130.py']
    frozen=json.loads((ROOT/'docs/implementation-contracts/P8-REF-0.1/freeze_manifest.json').read_text())['files']
    files+=[r['path'] for r in frozen if r['path']!='docs/IMPLEMENTATION_STATUS.md']
    for name in files:
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,target)
        assert sha(target)==sha(ROOT/name)
    binary=root/'.venv/Scripts';binary.mkdir(parents=True)
    shutil.copyfile(ROOT/'.venv/Scripts/python.exe',binary/'python.exe')
    shutil.copyfile(ROOT/'.venv/pyvenv.cfg',root/'.venv/pyvenv.cfg')
    packet(out/'EXACT_COPIED_SOURCE.json',{name:sha(root/name) for name in files})
    o=root/'.local/s2-laptop/s2-01-abcdef123456';(o/'ledgers').mkdir(parents=True)
    for name in ('grants','inspections','barriers'):(o/name).mkdir()
    c=Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456','g6_laptop','7712738307604140070',
        (18765,18766,18767),((18765,'GET','/health'),),profile='laptop')
    packet(o/'public.json',dict(config=asdict(c),fresh_s2=True))
    packet(o/'private_s1.json',dict(runtime_password='synthetic-unused-runtime-not-a-credential'))
    packet(o/'REAL_FIXTURE_ADMISSION.json',dict(synthetic_database_edge=True))
    packet(o/'CLEAN_SEEDED_ADMISSION.json',dict(synthetic_database_edge=True))
    (o/'authority.env').write_text('synthetic-unused-authority',encoding='utf8')
    directory=root/'.local/s2-laptop/authorizations';directory.mkdir()
    packet(directory/'USER_S2_BUDGET_APPROVAL_20261204.json',dict(namespace='S2_X06',approved_cap=6,approved_by='USER',
        synthetic_control_only=True,retries=0,S1_closed_cap=12))
    # Real native WAL, close deterministically; no source/history ledger opened.
    connection=sqlite3.connect(o/'ledgers/payment.sqlite3')
    connection.execute('PRAGMA journal_mode=WAL')
    connection.execute('CREATE TABLE charges (id TEXT)');connection.execute('CREATE TABLE callback_deliveries (id TEXT)')
    connection.commit();connection.close()
    sys.path.insert(0,str(root))
    # Compute the exact mirror source through actual source code, in a clean
    # helper interpreter, not by importing a second S2 authority in this parent.
    env={**os.environ,'PYTHONPATH':os.pathsep.join((str(root),str(ROOT/'.venv/Lib/site-packages'))),'PYTHON_DOTENV_DISABLED':'1','PYTHONDONTWRITEBYTECODE':'1'}
    hashes=json.loads(subprocess.check_output([str(binary/'python.exe'),'-B','-c','import json;from tools.g6_business.s2_profile import source_hashes;print(json.dumps(source_hashes()))'],cwd=root,env=env))
    manifest=dict(namespace='S2_X06',index=1,cap=6,scenario='VERIFY_NEW_DELIVERY',budget_before=0,budget_after=1,
        fixture=c.run_id,head='128441a601af15ca3a1cfafea404b585edf2fdb9',workspace=str(root),source_hashes=hashes,setup_limit=1,execution_limit=1,retry_limit=0,
        authority_sha256=sha(o/'authority.env'),budget_approval_sha256=sha(directory/'USER_S2_BUDGET_APPROVAL_20261204.json'))
    packet(o/'S2_EXECUTION_MANIFEST.json',manifest)
    packet(directory/'s2-01.allocation.once.json',dict(fixture=c.run_id,output=str(o),index=1,cap=6,manifest_sha256=sha(o/'S2_EXECUTION_MANIFEST.json')))
    # Observer ROOT belongs to the copied source; run its actual seal helper.
    code='from tools.g6_business.s1_ledger_observer import seal_new_clone;import hashlib,json;from pathlib import Path;p=Path('+repr(str(o/'ledgers/payment.sqlite3'))+');print(json.dumps(seal_new_clone(p,"abcdef123456",hashlib.sha256(p.read_bytes()).hexdigest(),"a"*64,official_creation=True)))'
    owner=json.loads(subprocess.check_output([str(binary/'python.exe'),'-B','-c',code],cwd=root,env=env))
    packet(o/'LEDGER_OBSERVER_OWNERSHIP.json',owner)
    now=datetime.now(timezone.utc)
    names=('S2_EXECUTION_MANIFEST.json','public.json','private_s1.json','REAL_FIXTURE_ADMISSION.json','CLEAN_SEEDED_ADMISSION.json','LEDGER_OBSERVER_OWNERSHIP.json')
    packet(o/'SETUP_REVIEW_APPROVAL.json',dict(verdict='PASS',reviewer='independent_setup_review',
        synthetic_control_authority_only=True,fixture=c.run_id,index=1,authorization_id=str(uuid4()),
        issued_at=now.isoformat(),not_after=(now+timedelta(seconds=180)).isoformat(),source_hashes=hashes,files={n:sha(o/n) for n in names}))
    (root/'sitecustomize.py').write_text(SHIM,encoding='utf8')
    return root,o,env,binary/'python.exe'


def call(root,o,env,python,label):
    with (root.parent/(label+'.stdout.log')).open('xb') as stdout,(root.parent/(label+'.stderr.log')).open('xb') as stderr:
        result=subprocess.run([str(python),'-B','-m','tools.g6_business.s2_profile','execute','--output',str(o)],
            cwd=root,env=env,stdout=stdout,stderr=stderr,timeout=40)
    packet(root.parent/(label+'.exit.json'),dict(exit_code=result.returncode,synthetic_edges=True,business_execution=False))
    return result.returncode


def main(output):
    output=Path(output).resolve();assert output.is_relative_to(ROOT/'.local') and not output.exists()
    output.mkdir();good=output/'good';good.mkdir();r,o,e,p=mirror(good)
    assert call(r,o,e,p,'first')==0
    boundary=json.loads((o/'CONTROLLED_BOUNDARY.json').read_text())
    assert boundary['same_issue'] and boundary['same_take'] and boundary['registry_empty_after_take'] and not boundary['business_started']
    consumed=sha(o/'SETUP_CONSUMED.json');intent=sha(o/'setup_intent.json')
    assert call(r,o,e,p,'replay')!=0
    assert sha(o/'SETUP_CONSUMED.json')==consumed and sha(o/'setup_intent.json')==intent
    assert not (o/'S2_RESULT.json').exists()
    for label,token in (('direct-missing','None'),('direct-wrong','object()')):
        with (good/(label+'.stdout.log')).open('xb') as stdout,(good/(label+'.stderr.log')).open('xb') as stderr:
            result=subprocess.run([str(p),'-B','-c','from tools.g6_business.s2_profile import run;run('+repr(str(o))+','+token+')'],
                cwd=r,env=e,stdout=stdout,stderr=stderr,timeout=15)
        packet(good/(label+'.exit.json'),dict(exit_code=result.returncode,synthetic_edges=True))
        assert result.returncode!=0 and sha(o/'SETUP_CONSUMED.json')==consumed and sha(o/'setup_intent.json')==intent
    blocked=output/'unrelated';blocked.mkdir();r2,o2,e2,p2=mirror(blocked)
    # Owned unrelated mock process exits naturally; guard must not terminate it.
    other=subprocess.Popen([sys._base_executable,'-B','-c','import time;time.sleep(12)','s2_child'],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        assert call(r2,o2,e2,p2,'survivor')!=0
        assert not (o2/'SETUP_CONSUMED.json').exists() and not (o2/'setup_intent.json').exists()
        assert other.poll() is None
    finally:other.wait(timeout=20)
    crashed=output/'crash';crashed.mkdir();r3,o3,e3,p3=mirror(crashed)
    assert call(r3,o3,{**e3,'CONTROL_CRASH_BEFORE_TAKE':'1'},p3,'crash-before-take')==77
    assert (o3/'SETUP_CONSUMED.json').exists() and not (o3/'setup_intent.json').exists()
    consumed3=sha(o3/'SETUP_CONSUMED.json')
    assert call(r3,o3,e3,p3,'restart-cannot-reissue')!=0 and sha(o3/'SETUP_CONSUMED.json')==consumed3
    packet(output/'RESULT.json',dict(passed=True,controls=['actual -m native venv+CIM+WAL dispatch to controlled boundary',
        'canonical producer/consumer single registry','durable consumption/source/fixture binding','replay denied without marker rewrite',
        'unrelated S2 process blocked/no authority consumed/no termination','direct missing/wrong token denied',
        'crash after durable consumption before take preserved; restart cannot recover token'],actual_business=False,actual_database_fixtures=0))
    print('S2 NATIVE CLI CONTROLS PASS; business NOT RUN')


if __name__=='__main__':main(sys.argv[1])
