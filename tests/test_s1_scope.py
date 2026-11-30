"""S1 adapters: actual implementations, no conftest fixture or business scenario."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tools.g6_business.adapter import Config,Denied,PendingIntegration
from tools.g6_business import s1_scope as scope

ROOT=Path(__file__).resolve().parents[1]


def config():
    return Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456',
        'doi_pin_g6_df268aa6e107','7712160968488140838',(18765,),((18765,'GET','/health'),),profile='pc')


def test_environment_excludes_privileged_fallbacks():
    injected={k:'SENTINEL_MUST_NOT_ESCAPE' for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL',
        'DATABASE_URL','PGPASSWORD','PGSERVICE','PGPASSFILE','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY',
        'PYTHONPATH','OBSERVER_PASSWORD','RUNTIME_PASSWORD','MIGRATOR_PASSWORD')}
    env=scope.child_environment(config(),'synthetic-runtime-password-32chars',{**os.environ,**injected})
    assert 'SENTINEL_MUST_NOT_ESCAPE' not in json.dumps(env)
    assert {k.upper() for k in env}<=scope.CHILD_KEYS
    assert env['PYTHON_DOTENV_DISABLED']=='1'


@pytest.mark.parametrize('role',['doi_pin_runtime','postgres','doi_pin_migrator','g6r_other'])
def test_wrong_runtime_denied_before_native_connect(monkeypatch,role):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:pytest.fail('Connection attempted'))
    with pytest.raises(Denied):scope.runtime_readonly(replace(config(),role=role),'synthetic-runtime-password-32chars')


def test_exact_runtime_no_privileged_or_endpoint_fallback(monkeypatch):
    import psycopg
    actual=[]
    monkeypatch.setattr(psycopg,'connect',lambda **kw:actual.append(kw) or 'connection')
    assert scope.runtime_readonly(config(),'synthetic-runtime-password-32chars')=='connection'
    assert actual[0]['user']==config().role and actual[0]['port']==5448
    assert actual[0]['hostaddr']=='127.0.0.1' and 'default_transaction_read_only=on' in actual[0]['options']


def test_provision_seed_uses_actual_scoped_wrapper_not_shared_fixture(monkeypatch):
    import app.seed,app.infrastructure.db
    calls=[]
    monkeypatch.setattr(scope,'provision_one',lambda *a:calls.append(('provision',a[2].schema,a[2].role)) or {'runtime':'test-only'})
    class DB:
        def __init__(self,settings):
            calls.append(('owner_binding',settings.schema,settings.database_url));self.engine=SimpleNamespace(dispose=lambda:calls.append(('dispose',)))
    monkeypatch.setattr(app.infrastructure.db,'Database',DB)
    monkeypatch.setattr(app.seed,'seed',lambda db,p,k:calls.append(('official_seed',set(p),set(k))))
    out=ROOT/'.local/business_adapter_controls'/uuid4().hex;out.mkdir(parents=True,exist_ok=False)
    admin='postgresql+psycopg://postgres:synthetic@127.0.0.1:5448/'+config().database
    migrator='postgresql+psycopg://doi_pin_migrator:synthetic@127.0.0.1:5448/'+config().database
    scope.provision_and_seed(ROOT,out,config(),admin,migrator)
    assert calls[0]==('provision',config().schema,config().role)
    assert calls[1]==('owner_binding',config().schema,migrator)
    assert calls[2]==('official_seed',{'admin','customer','technician'},{'S01','S02'})
    assert calls[-1]==('dispose',)
    with pytest.raises(Denied):scope.provision_and_seed(ROOT,out,config(),admin,migrator.replace(':5448/',':5449/'))


def test_reserved_entity_and_missing_live_session_refused():
    # Exercise actual request-admission query boundary, no synthetic accept token.
    c=config();info=SimpleNamespace(host='127.0.0.1',port=5448,dbname=c.database)
    class Connection:
        def __init__(self):self.info=info
        def execute(self,statement,params=None):
            return SimpleNamespace(fetchone=lambda:('on',) if str(statement)=='SHOW transaction_read_only'
                else (c.role,c.role) if str(statement)=='SELECT session_user,current_user'
                else ('doi_pin_migrator','g6_business:'+c.run_id) if str(statement).startswith('SELECT pg_get_userbyid') else None)
    # Exercise supported BEGIN all the way through the actual query boundary.
    body={'protocol_version':'0.3','expected_version':1,'note':'scope control',
          'statement':{'kind':'BEGIN_OPERATION','purpose':'VERIFY_NO_DELIVERY'}}
    swap=str(uuid4())
    begin=scope.RequestBinding('POST','/v1/swaps/'+swap+'/recovery/evidence','BEGIN_OPERATION',scope.body_hash(body),
        str(uuid4()),str(uuid4()),swap,str(uuid4()))
    with pytest.raises(Denied,match='S1_ACTUAL_ENTITY_SESSION'):scope.admit_request(c,Connection(),begin,body)
    req=scope.RequestBinding('POST','/v1/payments/'+str(uuid4())+'/refund','REFUND',scope.body_hash({}),
        str(uuid4()),str(uuid4()),str(uuid4()),str(uuid4()))
    with pytest.raises(Denied,match='S1_ACTION_NOT_IMPLEMENTED'):scope.admit_request(c,Connection(),req,{})
    with pytest.raises(Denied,match='S1_PAYLOAD'):scope.admit_request(c,Connection(),replace(req,body_sha256='wrong'),{})


def test_scoped_begin_admission_uses_actual_row_fields():
    c=config();swap,station,actor,session=map(str,(uuid4(),uuid4(),uuid4(),uuid4()))
    body={'protocol_version':'0.3','expected_version':1,'note':'scope control',
          'statement':{'kind':'BEGIN_OPERATION','purpose':'VERIFY_NO_DELIVERY'}}
    req=scope.RequestBinding('POST','/v1/swaps/'+swap+'/recovery/evidence','BEGIN_OPERATION',scope.body_hash(body),actor,session,swap,station)
    class Connection:
        info=SimpleNamespace(host='127.0.0.1',port=5448,dbname=c.database)
        def execute(self,q,params=None):
            s=str(q)
            value=('on',) if s=='SHOW transaction_read_only' else (c.role,c.role) if s=='SELECT session_user,current_user' else ('doi_pin_migrator','g6_business:'+c.run_id) if s.startswith('SELECT pg_get_userbyid') else ('TECHNICIAN','ACTIVE',None,True,station,str(uuid4())) if 'auth_sessions' in s else (1,)
            return SimpleNamespace(fetchone=lambda:value)
    # Synthetic query rows exercise implementation; not claimed as live admission.
    assert scope.admit_request(c,Connection(),req,body)
    with pytest.raises(Denied,match='S1_PAYLOAD'):scope.admit_request(c,Connection(),req,{**body,'note':'tampered'})


def test_scoped_dispatch_is_only_vertical_slice_controller(monkeypatch):
    from tools.g6_business import s1_runner
    calls=[]
    monkeypatch.setattr(s1_runner,'Slice',lambda out,c:calls.append((out,c)) or 'slice')
    assert scope.launch_s1('owned-output',config())=='slice'
    assert calls==[('owned-output',config())]
