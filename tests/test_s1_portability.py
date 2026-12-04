"""Portable synthetic controls; no PC raw evidence or live fixture needed."""
import json
import socket
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4
import subprocess
import sys

import pytest
from tools.g6_business.adapter import Config,Denied
from tools.g6_business.s1_profile import Profile,LAPTOP_HEAD
from tools.g6_business.s1_vertical import ledger_root,Policy
from tools.g6_business.s1_runner import Slice
from tools.g6_business import s1_execute,s1_eligibility


def cfg(profile='laptop'):
    database,identity=('g6_laptop','7712738307604140070') if profile=='laptop' else ('doi_pin_g6_df268aa6e107','7712160968488140838')
    return Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456',database,identity,(18765,18766,18767),((18765,'GET','/health'),),profile=profile)


@pytest.mark.parametrize('profile,port',[('pc',5448),('laptop',5449)])
def test_policy_query_and_slice_params_follow_explicit_profile(tmp_path,profile,port):
    c=cfg(profile);private={'runtime_password':'synthetic-runtime-password-32chars'}
    policy=Policy(tmp_path,c,private,lambda e:None)
    class NoDB(RuntimeError):pass
    observed=[]
    def capture(**kw):observed.append(kw);raise NoDB()
    policy.connect=capture
    with pytest.raises(NoDB):policy.query('SELECT 1')
    with pytest.raises(NoDB):s1_eligibility.collect(policy,None)
    sliced=object.__new__(Slice);sliced.config=c;sliced.private=private
    assert sliced.dbparams()['port']==port
    assert len(observed)==2 and all(x['port']==port for x in observed)


@pytest.mark.parametrize('origin',['seeded_fixture_origin','continuation_origin'])
def test_no_laptop_adoption_of_old_pc_approval_or_ledger(tmp_path,origin):
    (tmp_path/'public.json').write_text(json.dumps({'fresh_s1':True,origin:'PC-old-data'}))
    with pytest.raises(Denied,match='NO_LAPTOP_HISTORY_ADOPTION'):ledger_root(tmp_path,cfg())


def test_authority_has_no_pc_or_dotenv_fallback():
    with pytest.raises(Denied,match='EXPLICIT_LAPTOP_AUTHORITY'):s1_execute.authority(cfg())


def test_native_admission_matches_its_json_but_never_changed_facts():
    from tools.g6_business.s1_profile import same_admission
    actual={'identity':{'system_identifier':cfg().system_identifier},'runtime':{'tables':[('audit_events',True,False)]}}
    expected=json.loads(json.dumps(actual));same_admission(actual,expected)
    expected['identity']['system_identifier']='wrong'
    with pytest.raises(Denied,match='IMMEDIATE_REAL_ADMISSION'):same_admission(actual,expected)


def test_profile_and_global_once_binding(tmp_path,monkeypatch):
    from tools.g6_business import s1_profile as module
    root=tmp_path;output=root/'.local/s1-laptop/fixture3';output.mkdir(parents=True)
    monkeypatch.setattr(module,'ROOT',root)
    hashes={'reviewed_source':'0'*64};monkeypatch.setattr(s1_execute,'source_hashes',lambda:hashes)
    def command(args,**kw):
        return (LAPTOP_HEAD if args[1:3]==['rev-parse','HEAD'] else module.BRANCH if args[1:3]==['branch','--show-current'] else '').encode()
    monkeypatch.setattr(module.subprocess,'check_output',command)
    monkeypatch.setattr(module.subprocess,'run',lambda *a,**kw:type('Result',(),{'returncode':0})())
    (output/'authority.env').write_text('test-only-placeholder')
    profile={'profile':'laptop','head':LAPTOP_HEAD,'branch':module.BRANCH,'workspace':str(root),'authority_file':str(output/'authority.env'),'source_hashes':hashes,'fixture_index':3,'fixture_limit':9}
    (output/'environment_profile.json').write_text(json.dumps(profile));(output/'public.json').write_text(json.dumps({'fresh_s1':True,'config':asdict(cfg())}))
    binding=Profile.load(output)
    manifest={'fixture_runid':cfg().run_id,'budget_used_before':2,'budget_used_after':3,'fixture_limit':9,'source_hashes':hashes}
    (output/'S1_EXECUTION_MANIFEST.json').write_text(json.dumps(manifest));(output/'private_s1.json').write_text('{}')
    (output/'CLEAN_SEEDED_ADMISSION.json').write_text(json.dumps({'passed':True,'profile':'laptop','head':LAPTOP_HEAD,'fixture':cfg().run_id,'system_identifier':cfg().system_identifier}))
    gate={'verdict':'PASS','head':LAPTOP_HEAD,'profile':'laptop','fixture_runid':cfg().run_id,'output':str(output),'source_hashes':hashes,'authorization_id':str(uuid4())}
    for k,n in [('manifest_sha256','S1_EXECUTION_MANIFEST.json'),('admission_sha256','CLEAN_SEEDED_ADMISSION.json'),('profile_sha256','environment_profile.json'),('public_sha256','public.json'),('private_sha256','private_s1.json')]:gate[k]=module.sha(output/n)
    (output/'SETUP_REVIEW_APPROVAL.json').write_text(json.dumps(gate));token=binding.consume_setup()
    assert (root/'.local/s1-laptop/authorizations/fixture3.once.json').is_file()
    module.take_dispatch(output,token)
    with pytest.raises(Denied,match='NEW_IN_PROCESS_SETUP_DISPATCH'):module.take_dispatch(output,token)
    with pytest.raises(Denied,match='NEW_IN_PROCESS_SETUP_DISPATCH'):module.take_dispatch(output,None)
    binding.validate_consumed()
    marker=root/'.local/s1-laptop/authorizations/fixture3.once.json'
    old=marker.read_bytes();packet=json.loads(old);packet['output']='another-run';marker.write_text(json.dumps(packet))
    with pytest.raises(Denied,match='GLOBAL_FIXTURE_BINDING'):binding.validate_consumed()
    marker.write_bytes(old)
    with pytest.raises(Denied,match='NO_SETUP_REPLAY'):binding.consume_setup()
    profile['head']='4472b388ed45e4a83b76ad1ae53e747e4dd23157';(output/'environment_profile.json').write_text(json.dumps(profile))
    with pytest.raises(Denied,match='HEAD'):Profile.load(output)


def test_actual_owned_mock_ledger_empty_and_nonempty_refusal(tmp_path):
    import sqlite3
    from contextlib import closing
    from tools.g6_business.s1_ledger_observer import seal_new_clone
    from tools.g6_business.s1_profile import empty_mock_ledger
    (tmp_path/'ledgers').mkdir();ledger=tmp_path/'ledgers/payment.sqlite3'
    with closing(sqlite3.connect(ledger)) as db:
        db.execute('CREATE TABLE charges(id integer)');db.execute('CREATE TABLE callback_deliveries(id integer)')
        db.commit()
    import hashlib
    record=seal_new_clone(ledger,'synthetic',hashlib.sha256(ledger.read_bytes()).hexdigest(),'0'*64)
    (tmp_path/'LEDGER_OBSERVER_OWNERSHIP.json').write_text(json.dumps(record))
    empty_mock_ledger(tmp_path)
    with closing(sqlite3.connect(ledger)) as db:db.execute('INSERT INTO charges VALUES(1)');db.commit()
    with pytest.raises(Denied,match='LEDGER_SEAL_MISMATCH'):empty_mock_ledger(tmp_path)


@pytest.mark.parametrize('mode',['processed','pending_then_processed','rejected'])
def test_actual_standalone_publication_path(tmp_path,mode):
    root=Path(__file__).resolve().parents[1]
    (tmp_path/'control.json').write_text(json.dumps({'mode':mode}))
    import os
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    env['PYTHON_DOTENV_DISABLED']='1'
    command=[sys._base_executable,'-I','-B',str(root/'tools/g6_business/s1_vertical.py'),str(tmp_path),'publication_smoke']
    p=subprocess.run(command,env=env,capture_output=True,timeout=35)
    assert p.returncode==0,p.stderr.decode(errors='replace')
    result=json.loads((tmp_path/'PUBLICATION_CONTROL_RESULT.json').read_text())
    assert result['passed'] and result['actual_child_helper_module']=='__main__'
    assert result['receipt_publications']==(0 if mode=='rejected' else 1)
