"""Fixture3-specific recovery controls: synthetic edges, actual -m dispatch."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

import pytest

from test_s1_dispatch_cli import FILES, SHIM, ROOT, packet, sha
from tools.g6_business import s1_recovery
from tools.g6_business.adapter import Config, Denied
from dataclasses import asdict


@pytest.fixture
def recovery_cli(tmp_path,request):
    native=str(getattr(request,'param','')).startswith('native')
    root=tmp_path;package=root/'tools/g6_business';package.mkdir(parents=True)
    (root/'tools/__init__.py').write_text('')
    for n in FILES:
        shutil.copyfile(ROOT/'tools/g6_business'/n,package/n)
        assert sha(package/n)==sha(ROOT/'tools/g6_business'/n)
    (root/'sitecustomize.py').write_text(SHIM,encoding='utf8')
    if native:
        venv=root/'.venv/Scripts';venv.mkdir(parents=True)
        shutil.copyfile(ROOT/'.venv/Scripts/python.exe',venv/'python.exe')
        shutil.copyfile(ROOT/'.venv/pyvenv.cfg',root/'.venv/pyvenv.cfg')
        shutil.copyfile(ROOT/'.gitignore',root/'.gitignore')
    old=root/s1_recovery.ORIGINAL;old.mkdir(parents=True)
    (old/'ledgers').mkdir()
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(old/'ledgers/payment.sqlite3')) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE charges(id integer)');db.execute('CREATE TABLE callback_deliveries(id integer)')
        db.commit()
    c=Config(s1_recovery.FIXTURE,'phase5_test_'+s1_recovery.FIXTURE,'g6r_'+s1_recovery.FIXTURE,
        'g6_laptop','7712738307604140070',(18765,18766,18767),((18765,'GET','/health'),),profile='laptop')
    source={'historical_source':'f'*64};head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip() if native else '1'*40
    packet(old/'public.json',dict(config=asdict(c),fresh_s1=True))
    packet(old/'private_s1.json',dict(runtime_password='synthetic-unused-password-32'))
    (old/'authority.env').write_text('synthetic-unused-authority')
    packet(old/'environment_profile.json',dict(profile='laptop',head=head,
        branch='wip/phase8b-b1b-transfer-20261119',workspace=str(root),authority_file=str(old/'authority.env'),
        source_hashes=source,fixture_index=3,fixture_limit=9))
    packet(old/'S1_EXECUTION_MANIFEST.json',dict(fixture_runid=c.run_id,source_hashes=source,
        budget_used_before=2,budget_used_after=3,fixture_limit=9))
    packet(old/'REAL_FIXTURE_ADMISSION.json',dict(synthetic=True,
        identity=dict(database=c.database,system_identifier=c.system_identifier,port=5449),
        runtime=dict(accepted=True,role=c.role)))
    packet(old/'CLEAN_SEEDED_ADMISSION.json',dict(passed=True))
    packet(old/'cluster_after_provision.json',dict(data={c.schema:{'users':[3,'synthetic-digest'],
        'device_events':[10,'synthetic-digest'],'audit_events':[0,'synthetic-digest']}}))
    (old/'supervisor.log').write_text('Synthetic historical traceback s1_profile.py s1_execute.py take_dispatch NEW_IN_PROCESS_SETUP_DISPATCH')
    (old/'supervisor_exit.txt').write_text('1')
    packet(old/'ATTEMPT_FINAL_READONLY.json',dict(refusal='NEW_IN_PROCESS_SETUP_DISPATCH',
        all39_counts_unchanged=True,markers={n:False for n in ('setup_intent.json','source_execution.json','setup_complete.json','race_authorization_consumed.json')}))
    identifier=str(uuid4())
    gate=dict(verdict='PASS',head=head,profile='laptop',fixture_runid=c.run_id,output=str(old),
        source_hashes=source,authorization_id=identifier)
    for k,n in [('manifest_sha256','S1_EXECUTION_MANIFEST.json'),('admission_sha256','CLEAN_SEEDED_ADMISSION.json'),
        ('profile_sha256','environment_profile.json'),('public_sha256','public.json'),('private_sha256','private_s1.json')]:gate[k]=sha(old/n)
    packet(old/'SETUP_REVIEW_APPROVAL.json',gate)
    packet(old/'portable_setup_authorization_consumed.json',dict(authorization_id=identifier,
        source_hashes=source,head=head,profile_sha256=sha(old/'environment_profile.json')))
    directory=root/'.local/s1-laptop/authorizations';directory.mkdir()
    packet(directory/(identifier+'.once.json'),dict(output=str(old),profile='laptop',head=head,
        fixture=c.run_id,approval_sha256=sha(old/'SETUP_REVIEW_APPROVAL.json')))
    packet(directory/'fixture3.once.json',dict(output=str(old),head=head,fixture=c.run_id,
        authorization_id=identifier,budget_used_before=2,budget_used_after=3))
    packet(directory/'fixture3.provision.once.json',dict(output=str(old),fixture=c.run_id,
        budget_before=2,budget_after=3,manifest_sha256=sha(old/'S1_EXECUTION_MANIFEST.json')))
    repair=root/s1_recovery.REPAIR;repair.mkdir(parents=True)
    packet(repair/'fixture_artifacts_before.json',{str(p.relative_to(old)):sha(p) for p in old.rglob('*') if p.is_file()})
    packet(repair/'source_before_repair.json',source)
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    env.update(PYTHONPATH=str(root),PYTHON_DOTENV_DISABLED='1',PYTHONIOENCODING='utf8')
    if native:
        env.update(NATIVE_PREFLIGHT='1',PATH=os.environ['PATH'],GIT_DIR=str(ROOT/'.git'),
            GIT_WORK_TREE=str(root),GIT_OPTIONAL_LOCKS='0',
            PYTHONPATH=str(root)+os.pathsep+str(ROOT/'.venv/Lib/site-packages'))
    output=root/s1_recovery.ATTEMPT;calls=[]
    def call(stage='execute',mode='normal'):
        command=[str(root/'.venv/Scripts/python.exe') if native else sys.executable,
            '-B','-m','tools.g6_business.s1_recovery',stage,'--output',str(output)]
        p=subprocess.run(command,cwd=root,env={**env,'CONTROL_MODE':mode},capture_output=True,timeout=25)
        i=len(calls);calls.append(p.returncode)
        (root/f'recovery_{i}.stdout').write_bytes(p.stdout);(root/f'recovery_{i}.stderr').write_bytes(p.stderr)
        packet(root/f'recovery_{i}.result.json',dict(command=command,exit=p.returncode,mode=mode))
        return p
    p=call('prepare');assert p.returncode==0,p.stderr.decode(errors='replace')
    from tools.g6_business.s1_ledger_observer import seal_new_clone,ExclusiveFiles
    ledger=output/'ledgers/payment.sqlite3'
    if getattr(request,'param','')=='native_legacy':
        main=sha(ledger)
        with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True)) as db:
            assert db.execute('SELECT count(*) FROM charges').fetchone()==(0,)
        assert sha(ledger)==main
        with ExclusiveFiles(ledger) as sealed:
            record=dict(kind='S1_PREBUSINESS_LEDGER_OWNERSHIP_V1',ledger=str(ledger),fixture=c.run_id,
                provenance=dict(kind='REVIEWED_OBSERVER_COMPANIONS',evidence_sha256=sha(output/'historical_bindings.json')),files=sealed.facts)
    else:record=seal_new_clone(ledger,c.run_id,sha(old/'ledgers/payment.sqlite3'),sha(output/'historical_bindings.json'))
    packet(output/'LEDGER_OBSERVER_OWNERSHIP.json',record)
    p=call('admit');assert p.returncode==0,p.stderr.decode(errors='replace')
    now=datetime.now(timezone.utc)
    approval=dict(verdict='PASS',authorization_id=str(uuid4()),fixture=c.run_id,output=str(output),
        source_hashes={str(p.relative_to(root)):sha(p) for p in sorted(package.glob('*.py'))},
        issued_at=now.isoformat(),not_after=(now+timedelta(minutes=10)).isoformat(),
        ledger_ownership_sha256=sha(output/'LEDGER_OBSERVER_OWNERSHIP.json'))
    for k,n in [('request_sha256','recovery_request.json'),('history_sha256','historical_bindings.json'),
        ('live_sha256','LIVE_RECOVERY_ADMISSION.json'),('profile_sha256','environment_profile.json')]:approval[k]=sha(output/n)
    packet(root/'CONTROL_APPROVAL_DRAFT.json' if native else output/'RECOVERY_APPROVAL.json',approval)
    return root,old,output,call


def test_actual_recovery_cli_success_and_old_approval_preserved(recovery_cli):
    root,old,o,call=recovery_cli
    before={p:p.read_bytes() for p in old.rglob('*') if p.is_file() and not p.is_relative_to(o)}
    p=call();assert p.returncode==0,p.stderr.decode(errors='replace')
    b=json.loads((o/'CONTROLLED_BOUNDARY.json').read_text())
    assert b['same_issue'] and b['same_take'] and b['durable_validation'] and b['canonical_registry_empty']
    assert (o/'RECOVERY_CONSUMED.json').exists() and (o/'setup_intent.json').exists()
    assert all(p.read_bytes()==raw for p,raw in before.items())
    p=call();assert p.returncode!=0 and b'RECOVERY_PARTIAL_EXECUTION' in p.stderr


@pytest.mark.parametrize('mutation,code',[
    ('fixture','RECOVERY_REQUEST_BINDING'),('source','RECOVERY_NEW_APPROVAL'),
    ('uuid','RECOVERY_NEW_APPROVAL'),('evidence','RECOVERY_APPROVAL_BINDING'),
    ('ownership','RECOVERY_APPROVAL_LEDGER_OWNERSHIP'),
    ('missing_marker','FileNotFoundError'),('modified_marker','RECOVERY_GLOBAL_HISTORY'),
    ('expired','RECOVERY_APPROVAL_EXPIRED'),('long_window','RECOVERY_APPROVAL_EXPIRED'),
    ('partial','RECOVERY_PARTIAL_EXECUTION'),('device_ledger','RECOVERY_UNEXPLAINED_ATTEMPT_FILE'),
    ('history','RECOVERY_HISTORY_BYTES'),('digest','RECOVERY_HISTORY_BYTES')])
def test_recovery_refuses_ineligible_chain(recovery_cli,mutation,code):
    root,old,o,call=recovery_cli
    path=o/'RECOVERY_APPROVAL.json';gate=json.loads(path.read_text())
    if mutation=='fixture':
        p=o/'recovery_request.json';v=json.loads(p.read_text());v['fixture']='wrong';packet(p,v)
    elif mutation=='source':gate['source_hashes']={'wrong':'0'*64}
    elif mutation=='uuid':gate['authorization_id']=json.loads((old/'SETUP_REVIEW_APPROVAL.json').read_text())['authorization_id']
    elif mutation=='evidence':gate['live_sha256']='0'*64
    elif mutation=='ownership':gate['ledger_ownership_sha256']='0'*64
    elif mutation=='missing_marker':
        # Test sandbox only: corrupt synthetic history, never original artifacts.
        (root/'.local/s1-laptop/authorizations/fixture3.once.json').unlink()
    elif mutation=='modified_marker':
        p=root/'.local/s1-laptop/authorizations/fixture3.once.json';v=json.loads(p.read_text());v['fixture']='wrong';packet(p,v)
    elif mutation=='expired':
        now=datetime.now(timezone.utc);gate.update(issued_at=(now-timedelta(minutes=20)).isoformat(),not_after=(now-timedelta(minutes=10)).isoformat())
    elif mutation=='long_window':gate['not_after']=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    elif mutation=='partial':packet(o/'setup_intent.json',{})
    elif mutation=='device_ledger':(o/'ledgers/S01.sqlite3').write_bytes(b'unknown')
    elif mutation=='history':(old/'supervisor.log').write_text('different error')
    elif mutation=='digest':
        p=old/'cluster_after_provision.json';v=json.loads(p.read_text());v['data']['phase5_test_'+s1_recovery.FIXTURE]['users'][1]='different';packet(p,v)
    packet(path,gate)
    p=call();assert p.returncode!=0 and code.encode() in p.stderr,p.stderr.decode(errors='replace')
    assert not (o/'RECOVERY_CONSUMED.json').exists() and not (o/'CONTROLLED_BOUNDARY.json').exists()


def test_recovery_crash_restart_refuses_second_attempt(recovery_cli):
    root,old,o,call=recovery_cli
    p=call(mode='crash_before_take');assert p.returncode==77
    assert (o/'RECOVERY_CONSUMED.json').exists() and not (o/'setup_intent.json').exists()
    old_bytes=(o/'RECOVERY_CONSUMED.json').read_bytes()
    p=call();assert p.returncode!=0 and b'RECOVERY_PARTIAL_EXECUTION' in p.stderr
    assert (o/'RECOVERY_CONSUMED.json').read_bytes()==old_bytes


def test_concurrent_recovery_consumption_only_one_winner(recovery_cli):
    root,old,o,call=recovery_cli
    # Both real CLI processes pass the same immutable approval. One no-clobber
    # fixture claim wins; the other must refuse before launch.
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    env.update(PYTHONPATH=str(root),PYTHON_DOTENV_DISABLED='1',PYTHONIOENCODING='utf8')
    command=[sys.executable,'-B','-m','tools.g6_business.s1_recovery','execute','--output',str(o)]
    children=[subprocess.Popen(command,cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
    exits=[]
    for i,p in enumerate(children):
        stdout,stderr=p.communicate(timeout=25);exits.append(p.returncode)
        (root/f'concurrent_{i}.stdout').write_bytes(stdout);(root/f'concurrent_{i}.stderr').write_bytes(stderr)
    packet(root/'concurrent_results.json',dict(exits=exits,pids=[p.pid for p in children]))
    assert exits.count(0)==1 and sum(x!=0 for x in exits)==1
    assert (o/'RECOVERY_CONSUMED.json').exists()


def test_process_inventory_failure_is_not_empty(monkeypatch):
    from types import SimpleNamespace
    from tools.g6_business.s1_process_guard import inventory
    def denied(args,**kwargs):
        assert '-ErrorAction Stop' in args[-1] and "$ErrorActionPreference='Stop'" in args[-1]
        return SimpleNamespace(returncode=1,stdout=b'')
    monkeypatch.setattr(s1_recovery.subprocess,'run',denied)
    with pytest.raises(Denied,match='RECOVERY_PROCESS_INVENTORY'):
        inventory(ROOT,[str(ROOT/'.venv/Scripts/python.exe'),'-B','-m','tools.g6_business.s1_recovery',
            'admit','--output',str(ROOT/s1_recovery.ATTEMPT)])


def test_fresh_live_digest_mismatch_not_historical_corruption(recovery_cli):
    root,old,o,call=recovery_cli
    before=sha(old/'cluster_after_provision.json')
    p=call(mode='wrong_live_digest')
    assert p.returncode!=0 and b'RECOVERY_FULL_SEEDED_CONTENT' in p.stderr
    assert sha(old/'cluster_after_provision.json')==before
    assert not (o/'RECOVERY_CONSUMED.json').exists() and not (o/'CONTROLLED_BOUNDARY.json').exists()


@pytest.mark.parametrize('mode',['fail_second_publication','fail_third_publication'])
def test_partial_consumption_burns_claim_no_token_or_restart(recovery_cli,mode):
    root,old,o,call=recovery_cli
    p=call(mode=mode)
    assert p.returncode!=0 and b'CONTROLLED_RECOVERY_PUBLICATION_FAILURE' in p.stderr
    claim=root/'.local/s1-laptop/authorizations/fixture3.pre_setup_recovery01.once.json'
    assert claim.exists() and not (o/'RECOVERY_CONSUMED.json').exists()
    assert not (o/'setup_intent.json').exists() and not (o/'CONTROLLED_BOUNDARY.json').exists()
    before=claim.read_bytes()
    p=call()
    assert p.returncode!=0 and b'RECOVERY_ALREADY_CLAIMED' in p.stderr
    assert claim.read_bytes()==before


def test_original_consumed_profile_still_refuses_cli(recovery_cli):
    root,old,o,call=recovery_cli
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    env.update(PYTHONPATH=str(root),PYTHON_DOTENV_DISABLED='1',PYTHONIOENCODING='utf8')
    before=(old/'portable_setup_authorization_consumed.json').read_bytes()
    p=subprocess.run([sys.executable,'-B','-m','tools.g6_business.s1_profile','execute','--output',str(old)],
        cwd=root,env=env,capture_output=True,timeout=25)
    assert p.returncode!=0 and b'FINAL_SOURCE_BINDING' in p.stderr
    assert (old/'portable_setup_authorization_consumed.json').read_bytes()==before
    assert not (old/'setup_intent.json').exists()
    (root/'original_cli.stderr').write_bytes(p.stderr)
    packet(root/'original_cli.result.json',dict(exit=p.returncode))


def add_rebinding(root,o):
    """Synthetic immutable-old/new chain inside the isolated CLI source mirror."""
    prior={'pre_windows_guard_source':'e'*64}
    for n in ('environment_profile.json','recovery_request.json','S1_EXECUTION_MANIFEST.json'):
        p=o/n;v=json.loads(p.read_text());v['source_hashes']=prior;packet(p,v)
    p=o/'recovery_request.json';v=json.loads(p.read_text());v['manifest_sha256']=sha(o/'S1_EXECUTION_MANIFEST.json');packet(p,v)
    previous=root/'.local/g6-laptop/s1_fixture3_recovery_20261130_01';previous.mkdir(parents=True)
    packet(previous/'source_final.json',prior)
    (previous/'live_admission.log').write_text('synthetic RECOVERY_SURVIVING_PROCESS')
    (previous/'live_admission_exit.txt').write_text('1')
    packet(previous/'PROCESS_GUARD_MATCHING_COMMAND_DIAGNOSTIC.json',{'synthetic':True})
    evidence=root/'.local/g6-laptop/s1_windows_process_guard_20261130_01';evidence.mkdir(parents=True)
    source={str(p.relative_to(root)):sha(p) for p in sorted((root/'tools/g6_business').glob('*.py'))}
    packet(evidence/'source_final.json',source)
    (evidence/'results_final.xml').write_text('<testsuite tests="1" failures="0"/>')
    (evidence/'exit_final.txt').write_text('0')
    (evidence/'INDEPENDENT_TOOLING_REVIEW.md').write_text('synthetic binding control only')
    b=dict(kind='FIXTURE3_PROCESS_GUARD_REBIND01',verdict='PASS',fixture=s1_recovery.FIXTURE,
        source_before=prior,source_after=source,
        sealed_files={n:sha(o/n) for n in ('environment_profile.json','recovery_request.json','historical_bindings.json','S1_EXECUTION_MANIFEST.json')},
        prior_failure={n:sha(previous/n) for n in ('live_admission.log','live_admission_exit.txt','PROCESS_GUARD_MATCHING_COMMAND_DIAGNOSTIC.json')},
        review_evidence={n:sha(evidence/n) for n in ('source_final.json','results_final.xml','exit_final.txt','INDEPENDENT_TOOLING_REVIEW.md')})
    packet(o/'SOURCE_REBINDING.json',b)
    p=o/'RECOVERY_APPROVAL.json';g=json.loads(p.read_text())
    g.update(source_rebinding_sha256=sha(o/'SOURCE_REBINDING.json'),request_sha256=sha(o/'recovery_request.json'),profile_sha256=sha(o/'environment_profile.json'))
    packet(p,g)


def test_actual_recovery_cli_additive_rebinding_keeps_old_files(recovery_cli):
    root,old,o,call=recovery_cli
    add_rebinding(root,o)
    before={n:(o/n).read_bytes() for n in ('environment_profile.json','recovery_request.json','historical_bindings.json','S1_EXECUTION_MANIFEST.json')}
    p=call();assert p.returncode==0,p.stderr.decode(errors='replace')
    assert all((o/n).read_bytes()==v for n,v in before.items())


@pytest.mark.parametrize('wrong',['after','sealed','evidence','prior'])
def test_additive_rebinding_requires_exact_chain(recovery_cli,wrong):
    root,old,o,call=recovery_cli;add_rebinding(root,o)
    p=o/'SOURCE_REBINDING.json';b=json.loads(p.read_text())
    if wrong=='after':b['source_after']={'wrong':'0'*64}
    elif wrong=='sealed':b['sealed_files']['environment_profile.json']='0'*64
    elif wrong=='evidence':b['review_evidence']['results_final.xml']='0'*64
    else:b['source_before']={'wrong':'0'*64}
    packet(p,b)
    p=call();assert p.returncode!=0 and b'RECOVERY_' in p.stderr
    assert not (o/'RECOVERY_CONSUMED.json').exists()


@pytest.mark.parametrize('wrong_output',[False,True])
def test_no_arbitrary_prior_source_override(tmp_path,monkeypatch,wrong_output):
    from tools.g6_business import s1_profile
    monkeypatch.setattr(s1_profile,'ROOT',tmp_path)
    output=tmp_path/(s1_recovery.ATTEMPT if not wrong_output else '.local/s1-laptop/other')
    with pytest.raises(Denied,match='RECOVERY_SCOPED_SOURCE_OVERRIDE'):
        s1_profile.Profile.load(output,_expected_source={'unreviewed':'0'*64})
