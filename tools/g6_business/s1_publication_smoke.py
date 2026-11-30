"""Actual child/Simulator publication sequencing, synthetic transport, NO PostgreSQL."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import json,os,sys,sqlite3,socket
import httpx

from .adapter import require,Denied,atomic_json


def run(output,complete):
    from app.seed import demo_id
    from app.domain.recovery import canonical_hash
    from app.domain.device import validate_event
    from app.api.no_delivery_schemas import P8NDObservation
    from simulators.device.main import Simulator
    import psycopg
    require(complete.__module__=='__main__','ACTUAL_CHILD_SEQUENCE')
    require(not any(k in os.environ for k in ('DATABASE_ADMIN_URL','MIGRATION_DATABASE_URL','PGPASSWORD')),'SMOKE_NO_AUTHORITY')
    mode=json.loads((output/'control.json').read_text())['mode']
    require(mode in ('processed','pending_then_processed','rejected'),'CONTROL_MODE')
    def deny(*a,**kw):raise Denied('CONTROL_EXTERNAL_STORAGE_NETWORK_DENIED')
    psycopg.connect=deny;psycopg.Connection.connect=classmethod(deny);socket.socket.connect=deny
    native_sqlite=sqlite3.connect;ledger_path=(output/'synthetic_S01.sqlite3').resolve()
    def sqlite_bound(path,*a,**kw):
        require(Path(path).resolve()==ledger_path,'CONTROL_OWNED_LEDGER')
        return native_sqlite(path,*a,**kw)
    sqlite3.connect=sqlite_bound
    events={};states={};polls={};timeline=[];snapshot_count=0;trailing_id=None;observations=[]
    def transport(request):
        nonlocal snapshot_count,trailing_id
        body=json.loads(request.content) if request.content else {}
        if request.url.path=='/v1/device/events':
            identity=body['event_id'];validate_event(body)
            if identity not in events:
                events[identity]=body;polls[identity]=0
                if body['kind']=='SNAPSHOT':
                    snapshot_count+=1
                    if snapshot_count==3:trailing_id=identity
            require(events[identity]==body,'CONTROL_EVENT_IMMUTABILITY');polls[identity]+=1
            state='PROCESSED'
            if identity==trailing_id:
                if mode=='pending_then_processed' and polls[identity]<3:state='QUEUED'
                if mode=='rejected':state='REJECTED'
            states[identity]=state;timeline.append(dict(kind='source',id=identity,state=state,poll=polls[identity]))
            return httpx.Response(202,json=dict(event_id=identity,duplicate=polls[identity]>1,processing_state=state))
        if request.url.path in ('/v1/device/commands','/v1/device/recovery-tasks'):return httpx.Response(200,json=dict(items=[],next_cursor=None) if request.url.path.endswith('commands') else dict(items=[task]))
        if request.url.path=='/v1/device/recovery-observations':
            P8NDObservation.model_validate(body)
            require(bool(trailing_id) and all(v=='PROCESSED' for v in states.values()),'CONTROL_PREMATURE_PUBLICATION')
            observations.append(body['operation_id']);timeline.append(dict(kind='receipt',operation=body['operation_id']))
            return httpx.Response(202,json=dict(accepted=True,duplicate=False,id=str(uuid4())))
        require(False,'CONTROL_ROUTE')
    sim=Simulator('S01','synthetic-device-key-32characters','http://127.0.0.1:18765',ledger_path,scenario='nack',transport=httpx.MockTransport(transport))
    now=datetime.now(timezone.utc);operation=str(uuid4())
    context=dict(protocol_version='0.3',purpose='VERIFY_NO_DELIVERY',operation_id=operation,case_id=str(uuid4()),swap_id=str(uuid4()),station_id=str(demo_id('S01')),
        device_id=str(demo_id('device:S01')),customer_id=str(demo_id('customer')),created_by=str(demo_id('technician')),new_battery_id=str(demo_id('S01:battery:2')),
        expected_serial='S01-B002',supply_compartment_id=str(demo_id('S01:slot:2')),return_compartment_id=str(demo_id('S01:slot:1')),
        base_case_version=1,base_swap_version=1,created_at=now.isoformat(),expires_at=(now+timedelta(seconds=120)).isoformat())
    context['context_hash']=canonical_hash(context)
    task=dict(protocol_version='0.3',task_kind='VERIFY_NO_DELIVERY_INSPECT',effect_allowed=False,context=context)
    class ControlledAdmission:
        def eligible(self,ledger):
            rows=ledger.execute('SELECT id,receipt FROM events').fetchall()
            require(rows and all(json.loads(v[1])['processing_state']=='PROCESSED' and states[v[0]]=='PROCESSED' for v in rows),'CONTROL_SOURCE_NOT_PROCESSED')
            return dict(synthetic_transport=True,postgres_acceptance='NOT_RUN',events=len(rows))
    done=False;error_type=None
    try:
        sim.cycle()
        try:complete(sim,task,ControlledAdmission(),output)
        except RuntimeError as error:
            require(mode=='rejected' and str(error)=='DEVICE_EVENT_REJECTED_BY_WORKER','CONTROL_UNEXPECTED_FAILURE');error_type=type(error).__name__
        else:
            require(mode!='rejected','CONTROL_REJECTED_ACCEPTED');done=True
        row=sim.conn.execute('SELECT sent FROM nd_receipts WHERE operation_id=?',(operation,)).fetchone()
        require(row is not None and row[0]==(0 if mode=='rejected' else 1),'CONTROL_DURABLE_RECEIPT_STATE')
        require(len(observations)==(0 if mode=='rejected' else 1),'CONTROL_PUBLICATION_COUNT')
        if mode=='pending_then_processed':require(polls[trailing_id]>=3 and any(v.get('state')=='QUEUED' for v in timeline),'CONTROL_PENDING_EXERCISED')
        result=dict(passed=True,mode=mode,actual_child_helper_module=complete.__module__,pid=os.getpid(),parent_pid=os.getppid(),
            command=sys.argv,done=done,receipt_sent=row[0],receipt_publications=len(observations),timeline=timeline,
            expected_error=error_type,synthetic_transport=True,postgres_acceptance='NOT_RUN',external_effects=0)
    finally:sim.close()
    atomic_json(output/'PUBLICATION_CONTROL_RESULT.json',result)
    print(json.dumps(dict(control=mode,passed=True,receipt_publications=len(observations),done=done)),flush=True)
