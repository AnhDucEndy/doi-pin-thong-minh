"""Affected complete-proof admission, dynamic review and real OS supervision."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
from dataclasses import asdict
import json,os,subprocess,sys,time
from uuid import uuid4

import pytest

from tools.g6_business.adapter import Config,Denied
from tools.g6_business.s1_eligibility import verify_history
from tools.g6_business.s1_runner import Processes,wait
from tools.g6_business.s1_review_envelope import revalidate_review
from tools.g6_business.s1_fresh import review_gate,sha
from tools.g6_business.s1_execute import source_hashes

ROOT=Path(__file__).resolve().parents[1]


def config():return Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456','doi_pin_g6_df268aa6e107','7712160968488140838',(18765,18766,18767),((18765,'GET','/health'),),profile='pc')


def history():
    from app.domain.device import validate_event
    now=datetime.now(timezone.utc);boot=uuid4();device=dict(id=uuid4(),station_id=uuid4(),boot_id=boot,last_seq=6,enabled=True,last_received_at=now-timedelta(seconds=1))
    local=[];events=[];bms=[]
    for i in range(7):
        observed=now-timedelta(seconds=2)+timedelta(milliseconds=i);received=now-timedelta(seconds=1)+timedelta(milliseconds=i)
        payload=({'slots':[],'command_ledger':[]} if i==0 else {'health':'OK'} if i==1 else dict(battery_id=str(uuid4()),soc=90,soh=95,temperature_c=25,fault_codes=[]))
        body=dict(event_id=str(uuid4()),boot_id=str(boot),seq=i,kind='SNAPSHOT' if i==0 else 'HEARTBEAT' if i==1 else 'TELEMETRY',observed_at=observed.isoformat(),payload=payload)
        if i>=2:body['compartment_id']=str(uuid4())
        _,digest=validate_event(body)
        row=dict(id=UUID(body['event_id']),device_id=device['id'],boot_id=boot,seq=i,kind=body['kind'],payload=payload,payload_hash=digest,observed_at=observed,received_at=received,processed_at=now,accepted=True,processing_error=None)
        events.append(row);local.append(dict(id=body['event_id'],body=body,sent=1,receipt=dict(event_id=body['event_id'],processing_state='PROCESSED')))
        if i>=2:bms.append(dict(event_id=row['id'],battery_id=UUID(payload['battery_id']),quality_ok=True,measured_at=observed,received_at=received))
    return local,events,device,bms,now


from uuid import UUID


def test_complete_clean_history_actual_admission():
    assert verify_history(*history())['actual_events']==7


def test_old_rejected_seven_plus_clean_current_boot_refused():
    old,rows,_,_,_=history();local,current,device,bms,now=history()
    for entry,row in zip(old,rows):
        row.update(accepted=False,processing_error='EVENT_STALE_OR_FUTURE');entry['receipt']['processing_state']='REJECTED'
    # Even a perfect fresh suffix and transport terminal outcomes cannot pass.
    with pytest.raises(Denied,match='SOURCE_NOT_ACCEPTED_PROCESSED'):verify_history(old+local,rows+current,device,bms,now)


@pytest.mark.parametrize('mutation',[
    lambda l,e,d,b:l[0].update(sent=0),
    lambda l,e,d,b:l[0].update(receipt={'event_id':l[0]['id'],'processing_state':'QUEUED'}),
    lambda l,e,d,b:e[0].update(processed_at=None),
    lambda l,e,d,b:e.pop(),
    lambda l,e,d,b:l.pop(),
    lambda l,e,d,b:e[0].update(payload_hash='0'*64),
    lambda l,e,d,b:e[0].update(boot_id=uuid4()),
    lambda l,e,d,b:e[0].update(seq=12),
    lambda l,e,d,b:e[0].update(id=uuid4()),
    lambda l,e,d,b:d.update(last_seq=5),
    lambda l,e,d,b:b[0].update(battery_id=uuid4()),
    lambda l,e,d,b:b[0].update(measured_at=b[0]['measured_at']-timedelta(seconds=30)),
    lambda l,e,d,b:b[0].update(quality_ok=False),
    lambda l,e,d,b:d.update(last_received_at=d['last_received_at']-timedelta(seconds=30)),
    lambda l,e,d,b:l.clear()])
def test_actual_complete_admission_negative_controls(mutation):
    local,events,device,bms,now=history();mutation(local,events,device,bms)
    with pytest.raises(Denied):verify_history(local,events,device,bms,now)


def test_transport_terminal_rejected_is_not_positive_proof():
    local,events,device,bms,now=history();local[0]['receipt']['processing_state']='REJECTED'
    with pytest.raises(Denied,match='SOURCE_LOCAL_DISPOSITION'):verify_history(local,events,device,bms,now)


def subprocess_owner(tmp_path,kind,mode):
    directory=tmp_path/('child-'+kind);directory.mkdir()
    code="""import os,sys,json,time
from pathlib import Path
p=Path(sys.argv[1]);mode=sys.argv[2]
def event(i,name):(p/('event-%05d.json'%i)).write_text(json.dumps(dict(event=name,pid=os.getpid(),parent_pid=os.getppid())))
event(1,'enter');event(2,'ready')
if mode=='failure':time.sleep(.25);sys.exit(23)
if mode=='abnormal':event(3,'intentional_abnormal');sys.exit(17)
while not (p/'stop.json').exists():time.sleep(.01)
event(3,'completed')
"""
    script=tmp_path/(kind+'.py');script.write_text(code)
    stdout=(tmp_path/(kind+'.out')).open('xb');stderr=(tmp_path/(kind+'.err')).open('xb')
    command=[sys._base_executable,'-I','-B',str(script),str(directory),mode]
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    p=subprocess.Popen(command,env=env,stdout=stdout,stderr=stderr,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return p,(stdout,stderr)


def test_actual_child_failure_interrupts_wait_and_aborts_owned_workers(tmp_path):
    s=Processes(ROOT,tmp_path,config())
    try:
        with s.record_lock:
            for kind,mode in [('device_worker','normal'),('sim','failure')]:
                p,streams=subprocess_owner(tmp_path,kind,mode);s.owned[p.pid]=p;s.kinds[p.pid]=kind;s.logs[p.pid]=streams
        started=time.monotonic()
        with pytest.raises(Denied,match='S1_REQUIRED_CHILD_EXIT'):wait(lambda:False,'synthetic receipt',5,check=s.check_required)
        s.terminate_remaining()
        assert time.monotonic()-started<2
        assert s.failure['kind']=='sim' and s.failure['exit_code']==23
        assert len(s.exits)==2 and all(p.poll() is not None for p in s.owned.values())
        records=[json.loads(p.read_text()) for p in s.output.glob('event_*.json')]
        assert any(v['event']=='unexpected_required_exit' and v['exit_code']==23 for v in records)
        assert len([v for v in records if v['event']=='failure_wait'])==2
    finally:s.terminate_remaining();s.stop_monitor()


def test_actual_normal_stop_and_intentional_abnormal_are_not_monitor_failures(tmp_path):
    s=Processes(ROOT,tmp_path,config())
    try:
        with s.record_lock:
            p,streams=subprocess_owner(tmp_path,'api0','normal');s.owned[p.pid]=p;s.kinds[p.pid]='api0';s.logs[p.pid]=streams
        s.ready(p);assert s.stop_integration(p)==0
        with s.record_lock:
            p,streams=subprocess_owner(tmp_path,'write_probe','abnormal');s.owned[p.pid]=p;s.kinds[p.pid]='write_probe';s.logs[p.pid]=streams
        assert s.wait_integration(p,expected=17)==17
        s.check_required();assert s.failure is None
    finally:s.terminate_remaining();s.stop_monitor()


def review_fixture():
    device,station,boot,slot=map(str,(uuid4(),uuid4(),uuid4(),uuid4()))
    old=dict(device_id=device,station_id=station,boot_id=boot,last_seq=6,event_ids=['old'],event_hashes={'old':'hash'},events=[dict(id='old',boot_id=boot,seq=6,kind='TELEMETRY',received_at='old')])
    before=dict(devices=[dict(id=device,boot_id=boot,last_seq=6,last_received_at='old',version=7)],compartments=[dict(id=slot,station_id=station,service_state='ACTIVE',version=1,observed_at='old')],audit_events=[],ledger=dict(nd_journal=[[1,'events']],fence=['ACTIVE']),case_version=3,payments=['SUCCEEDED'],holds=[1,2,3])
    after=deepcopy(before);new=deepcopy(old)
    extra=[dict(id='new',boot_id=boot,seq=7,kind='SNAPSHOT',received_at='new')]
    new.update(last_seq=7,event_ids=['old','new'],event_hashes={'old':'hash','new':'newhash'},events=old['events']+extra)
    after['devices'][0].update(last_seq=7,last_received_at='new',version=8)
    after['compartments'][0].update(version=2,observed_at='new')
    after['audit_events']=[dict(id='audit',aggregate_id='new',action='DEVICE_EVENT_PROCESSED',after_data=dict(accepted=True,error=None))]
    after['ledger']['nd_journal'].append([2,'events'])
    return before,after,old,new


def test_dynamic_review_accepts_only_explicit_coherent_telemetry_envelope():
    assert revalidate_review(*review_fixture())['renewal_events']==1


@pytest.mark.parametrize('mutation',[
    lambda b,a,o,n:a.update(case_version=4),lambda b,a,o,n:a['payments'].append('extra'),
    lambda b,a,o,n:a['ledger'].update(fence=[]),lambda b,a,o,n:n.update(boot_id=str(uuid4())),
    lambda b,a,o,n:n['event_hashes'].update(old='changed'),lambda b,a,o,n:n['events'][-1].update(kind='COMMAND_ACK'),
    lambda b,a,o,n:a['devices'][0].update(last_received_at='invented'),
    lambda b,a,o,n:a['compartments'][0].update(version=3),
    lambda b,a,o,n:a['audit_events'][0].update(action='OTHER'),lambda b,a,o,n:a['ledger']['nd_journal'].append([3,'FENCE'])])
def test_dynamic_review_refuses_domain_or_unapproved_source_drift(mutation):
    b,a,o,n=review_fixture();mutation(b,a,o,n)
    with pytest.raises(Denied):revalidate_review(b,a,o,n)


@pytest.mark.parametrize('mutation',[None,'public','manifest','source','fixture'])
def test_actual_fresh_review_manifest_bindings(tmp_path,mutation):
    c=config();public=dict(config=asdict(c));(tmp_path/'public.json').write_text(json.dumps(public))
    hashes=source_hashes();manifest=dict(source_hashes=hashes,public_sha256=sha(tmp_path/'public.json'))
    (tmp_path/'S1_EXECUTION_MANIFEST.json').write_text(json.dumps(manifest))
    gate=dict(verdict='PASS',source_hashes=hashes,fixture_runid=c.run_id,manifest_sha256=sha(tmp_path/'S1_EXECUTION_MANIFEST.json'))
    if mutation=='public':public['fresh_s1']=True;(tmp_path/'public.json').write_text(json.dumps(public))
    elif mutation=='manifest':gate['manifest_sha256']='0'*64
    elif mutation=='source':gate['source_hashes']={}
    elif mutation=='fixture':gate['fixture_runid']='000000000000'
    (tmp_path/'approval.json').write_text(json.dumps(gate))
    if mutation:
        with pytest.raises(Denied):review_gate(tmp_path,'approval.json')
    else:review_gate(tmp_path,'approval.json')
