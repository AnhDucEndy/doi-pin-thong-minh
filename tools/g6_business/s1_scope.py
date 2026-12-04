"""S1-only authority boundaries. No legacy fixture or launch imports.

No operation occurs on import. Provisioning is explicit and never child-owned.
General business launch remains denied in adapter.Supervisor.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
from uuid import UUID

from psycopg import sql

from .adapter import require, PendingIntegration
from .admission import admit, binding
from .native import database_parameters
from .provision import provision_one, authority_parameters

SYSTEM_KEYS=frozenset({'SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC'})
CHILD_KEYS=SYSTEM_KEYS|{'PYTHON_DOTENV_DISABLED','PYTHONDONTWRITEBYTECODE','S1_CONFIG','S1_RUNTIME_PASSWORD'}


def child_environment(config,password,parent):
    """Never copy arbitrary supervisor env, even temporarily."""
    from dataclasses import asdict
    config.validate()
    require(len(password)>=24,'S1_RUNTIME_SECRET')
    env={k:v for k,v in parent.items() if k.upper() in SYSTEM_KEYS}
    env.update(PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',
               S1_CONFIG=json.dumps(asdict(config)),S1_RUNTIME_PASSWORD=password)
    require({k.upper() for k in env}<=CHILD_KEYS,'S1_CHILD_ENV')
    return env


def provision_and_seed(root,output,config,admin_url,migration_url):
    """Trusted supervisor only. Reuse official seed and dedicated-role wrapper.

    Caller must finalize finite manifest and pass resource/preservation gate first.
    Does not call conftest.environment or the shared-runtime provision entrypoint.
    """
    from app.seed import seed
    from app.config import Settings
    from app.infrastructure.db import Database
    authority_parameters(config,admin_url,'postgres')
    authority_parameters(config,migration_url,'doi_pin_migrator')
    private=provision_one(root,output,config,admin_url,migration_url)
    passwords={k:secrets.token_urlsafe(36) for k in ('admin','customer','technician')}
    keys={k:secrets.token_urlsafe(36) for k in ('S01','S02')}
    db=Database(Settings(migration_url,config.schema))
    try:seed(db,passwords,keys)
    finally:db.engine.dispose()
    with (Path(output)/'seed_private.json').open('x',encoding='utf-8') as f:
        json.dump(dict(passwords=passwords,device_keys=keys),f)
    return private


def runtime_readonly(config,password):
    """Actual native path; no dotenv/default credentials or shared role fallback."""
    import psycopg
    config.validate()
    data,extra=database_parameters(config,password,'',dict(host='127.0.0.1',hostaddr='127.0.0.1',
        port=config.target[0],dbname=config.database,user=config.role,password=password))
    return psycopg.connect(**data,**extra)


@dataclass(frozen=True)
class RequestBinding:
    method:str
    path:str
    action:str
    body_sha256:str
    principal_id:str
    session_id:str
    swap_id:str
    station_id:str


def body_hash(body):
    return hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def admit_request(config,connection,request,body):
    """Extra harness scope, never a replacement for Backend authorization.

    Requires actual fixture-owned rows and exact principal/session; reserved UUIDs
    do not become authority by passing syntax validation.
    """
    binding(config,connection)
    require(connection.execute('SELECT session_user,current_user').fetchone()==(config.role,config.role),'S1_RUNTIME_ROLE')
    marker=connection.execute("SELECT pg_get_userbyid(nspowner),obj_description(oid,'pg_namespace') FROM pg_namespace WHERE nspname=%s",(config.schema,)).fetchone()
    require(marker==('doi_pin_migrator','g6_business:'+config.run_id),'S1_FIXTURE_OWNERSHIP')
    require(request.method=='POST' and request.body_sha256==body_hash(body),'S1_PAYLOAD')
    for value in (request.principal_id,request.session_id,request.swap_id,request.station_id):UUID(value)
    allowed={
        'BEGIN_OPERATION':('/v1/swaps/'+request.swap_id+'/recovery/evidence','TECHNICIAN'),
        'VERIFY_NO_DELIVERY_DECIDE':('/v1/swaps/'+request.swap_id+'/recovery/evidence','TECHNICIAN'),
    }
    require(request.action in allowed,'S1_ACTION_NOT_IMPLEMENTED')
    from app.api.no_delivery_schemas import P8NDBeginRequest, P8NDDecideRequest
    (P8NDBeginRequest if request.action=='BEGIN_OPERATION' else P8NDDecideRequest).model_validate(body)
    path,role=allowed[request.action]
    require(request.path==path and body.get('protocol_version')=='0.3'
            and body.get('statement',{}).get('kind')==request.action,'S1_EXACT_ROUTE_ACTION')
    q=sql.SQL('SELECT u.role,u.state,s.revoked_at,s.expires_at>clock_timestamp(),w.station_id,w.customer_id '
        'FROM {}.auth_sessions s JOIN {}.users u ON u.id=s.user_id CROSS JOIN {}.swap_transactions w '
        'WHERE s.id=%s AND u.id=%s AND w.id=%s').format(*[sql.Identifier(config.schema)]*3)
    row=connection.execute(q,(request.session_id,request.principal_id,request.swap_id)).fetchone()
    require(row is not None and row[:4]==(role,'ACTIVE',None,True) and str(row[4])==request.station_id,'S1_ACTUAL_ENTITY_SESSION')
    assignment=connection.execute(sql.SQL('SELECT 1 FROM {}.user_station_assignments WHERE user_id=%s AND station_id=%s').format(sql.Identifier(config.schema)),(request.principal_id,request.station_id)).fetchone()
    require(assignment is not None,'S1_STATION_ASSIGNMENT')
    return True


def launch_s1(output,config):
    """Only the competing-successor controller; race has a separate review gate."""
    from .s1_vertical import read
    if read(Path(output)/'S1_EXECUTION_MANIFEST.json').get('x05_index') in range(6,11):
        from .s1_x05 import X05Slice
        return X05Slice(output,config)
    from .s1_runner import Slice
    return Slice(output,config)
