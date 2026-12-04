"""Actual controller -> real JSON sink -> owned HTTP/process paths; no fixture DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from dataclasses import asdict
from uuid import uuid4
import hashlib,json,os,socket,subprocess,sys,time

import pytest

from tools.g6_business import adapter
from tools.g6_business.adapter import Config,Denied
from tools.g6_business.s1_runner import Slice,wait
from tools.g6_business.s1_failure import execute_with_lifecycle


def owned_slice(out):
    sockets=[socket.socket() for _ in range(3)]
    for s in sockets:s.bind(('127.0.0.1',0))
    ports=tuple(s.getsockname()[1] for s in sockets)
    c=Config('abcdef123456','phase5_test_abcdef123456','g6r_abcdef123456','g6_laptop','7712738307604140070',ports,((ports[0],'GET','/health'),),profile='laptop')
    for s in sockets:s.close()
    (out/'grants').mkdir();(out/'public.json').write_text(json.dumps(dict(config=asdict(c),fresh_s1=True)))
    (out/'private_s1.json').write_text(json.dumps(dict(runtime_password='synthetic-unused-runtime-password',grant_key='synthetic-unused-grant-key')))
    sliced=Slice(out,c)
    def no_database(*a,**kw):pytest.fail('Control must never connect to PostgreSQL')
    sliced.policy.connect=no_database
    return sliced


def launch_control(sliced,kind='api0',mode='server'):
    out=sliced.output;directory=out/('child-'+kind);directory.mkdir()
    code=r'''import os,sys,json,time
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from uuid import uuid4
p=Path(sys.argv[1]);port=int(sys.argv[2]);mode=sys.argv[3];n=0
def event(name,**extra):
 global n
 n+=1;dest=p/('event-%05d.json'%n);tmp=p/(dest.name+'.'+uuid4().hex+'.tmp')
 tmp.write_text(json.dumps(dict(event=name,pid=os.getpid(),parent_pid=os.getppid(),**extra)));tmp.rename(dest)
event('enter')
if mode=='failure':event('ready');time.sleep(.3);sys.exit(23)
if mode=='idle':
 event('ready')
 while not (p/'stop.json').exists():time.sleep(.02)
 event('completed');sys.exit(0)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  rows=[json.loads(v.read_text()) for v in sorted((p.parent/'processes').glob('event_*.json'))]
  dispatch=[v for v in rows if v['event']=='controller_dispatch']
  with (p/'http_observations.jsonl').open('a') as f:f.write(json.dumps(dict(dispatch_count=len(dispatch),utc=dispatch[-1]['utc'] if dispatch else None,path=self.path))+'\n')
  raw=json.dumps(dict(status='ok',database='connected',postgresql_version='17.12')).encode()
  self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
server=HTTPServer(('127.0.0.1',port),Handler);server.timeout=.05;event('ready')
while not (p/'stop.json').exists():server.handle_request()
server.server_close();event('completed')
'''
    script=out/(kind+'-control.py');script.write_text(code)
    streams=((out/(kind+'.stdout.log')).open('xb'),(out/(kind+'.stderr.log')).open('xb'))
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC')}
    command=[sys._base_executable,'-I','-B',str(script),str(directory),str(sliced.config.ports[0]),mode]
    with sliced.s.record_lock:
        p=subprocess.Popen(command,env=env,stdout=streams[0],stderr=streams[1],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        sliced.s.owned[p.pid]=p;sliced.s.kinds[p.pid]=kind;sliced.s.logs[p.pid]=streams;sliced.procs[kind]=p
        sliced.s.record(dict(event='control_owned_start',pid=p.pid,parent_pid=os.getpid(),kind=kind,command=command))
    sliced.s.ready(p)
    return p


def request_count(sliced):
    path=sliced.output/'child-api0/http_observations.jsonl'
    return len(path.read_text().splitlines()) if path.exists() else 0


def test_real_dispatch_sink_before_http_and_normal_close(tmp_path):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    result=execute_with_lifecycle(sliced,lambda:sliced.request('GET','/health'))
    assert result[0]['status']=='ok' and request_count(sliced)==1
    observation=json.loads((tmp_path/'child-api0/http_observations.jsonl').read_text())
    assert observation['dispatch_count']==1 and observation['utc'].endswith('Z')
    assert datetime.fromisoformat(observation['utc'].replace('Z','+00:00')).tzinfo==timezone.utc
    lifecycle=json.loads((tmp_path/'S1_PROCESS_LIFECYCLE.json').read_text())
    assert lifecycle['status']=='COMPLETED' and lifecycle['success'] and lifecycle['all_owned_waited']
    assert any(v['event']=='integration_wait' and v['exit_code']==0 for v in lifecycle['events'])


@pytest.mark.parametrize('unsupported',[uuid4(),datetime.now(timezone.utc),Path('not-json'),{1,2}])
def test_unsupported_dispatch_value_blocks_http_through_real_sink(tmp_path,unsupported):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    original=sliced.s.record
    def bad_record(value):
        if value['event']=='controller_dispatch':value={**value,'unsupported':unsupported}
        return original(value)
    sliced.s.record=bad_record
    with pytest.raises(TypeError):execute_with_lifecycle(sliced,lambda:sliced.request('GET','/health'))
    assert request_count(sliced)==0 and all(p.poll() is not None for p in sliced.procs.values())
    primary=json.loads((tmp_path/'PRIMARY_FAILURE.json').read_text())
    assert primary['captured_before_teardown'] and primary['primary']['type']=='TypeError' and primary['primary']['frames']
    assert json.loads((tmp_path/'S1_PROCESS_LIFECYCLE.json').read_text())['status']=='INCOMPLETE'
    assert all(json.loads(p.read_text()) for p in (tmp_path/'processes').glob('event_*.json'))


def test_failed_atomic_publication_blocks_http_but_cannot_prevent_abort(tmp_path,monkeypatch):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    native_rename=adapter.os.rename
    def failed(source,destination,*a,**kw):
        if Path(destination).parent==sliced.s.output:raise PermissionError('Injected publication failure')
        return native_rename(source,destination,*a,**kw)
    monkeypatch.setattr(adapter.os,'rename',failed)
    with pytest.raises(PermissionError):execute_with_lifecycle(sliced,lambda:sliced.request('GET','/health'))
    assert request_count(sliced)==0 and set(sliced.s.owned)==sliced.s.exits
    assert list((tmp_path/'processes').glob('*.tmp'))
    assert all(json.loads(p.read_text()) for p in (tmp_path/'processes').glob('event_*.json'))
    lifecycle=json.loads((tmp_path/'S1_PROCESS_LIFECYCLE.json').read_text())
    assert lifecycle['status']=='INCOMPLETE' and lifecycle['actual_abort_records']
    assert any(v['event']=='failure_wait' for v in lifecycle['actual_abort_records'])


def test_actual_fsync_failure_leaves_only_unpublished_temp(tmp_path,monkeypatch):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    native_fsync=adapter.os.fsync;record=sliced.s.record;active=[False]
    def fsync(fd):
        if active[0]:raise OSError('Injected fsync failure')
        return native_fsync(fd)
    def during_dispatch(value):
        active[0]=value['event']=='controller_dispatch'
        try:return record(value)
        finally:active[0]=False
    sliced.s.record=during_dispatch;monkeypatch.setattr(adapter.os,'fsync',fsync)
    with pytest.raises(OSError):execute_with_lifecycle(sliced,lambda:sliced.request('GET','/health'))
    assert request_count(sliced)==0 and set(sliced.s.owned)==sliced.s.exits
    assert list((tmp_path/'processes').glob('*.tmp'))
    assert not any(json.loads(p.read_text())['event']=='controller_dispatch' for p in (tmp_path/'processes').glob('event_*.json'))


def test_primary_survives_lifecycle_publication_failure(tmp_path,monkeypatch):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    native_rename=adapter.os.rename
    def failed(source,destination,*a,**kw):
        if Path(destination).name=='S1_PROCESS_LIFECYCLE.json':raise PermissionError('Injected lifecycle export failure')
        return native_rename(source,destination,*a,**kw)
    monkeypatch.setattr(adapter.os,'rename',failed)
    def operation():raise RuntimeError('Synthetic primary retained')
    with pytest.raises(RuntimeError):execute_with_lifecycle(sliced,operation)
    assert not (tmp_path/'S1_PROCESS_LIFECYCLE.json').exists() and set(sliced.s.owned)==sliced.s.exits
    summary=json.loads((tmp_path/'FAILURE_SUMMARY.json').read_text())
    assert summary['primary']['type']=='RuntimeError' and summary['secondary'][0]['type']=='PermissionError'
    assert json.loads((tmp_path/'LIFECYCLE_EXPORT_FAILURE.json').read_text())['summary']['status']=='INCOMPLETE'


@pytest.mark.parametrize('raw',[b'{"event":',b'{"run_id":"abcdef123456","supervisor_pid":true,"monotonic":NaN,"event":null}'])
def test_corrupt_abort_export_preserves_primary_and_original_bytes(tmp_path,raw):
    sliced=owned_slice(tmp_path);launch_control(sliced);bad=tmp_path/'processes/event_9999.json'
    class PrimaryControlError(RuntimeError):pass
    def operation():bad.write_bytes(raw);raise PrimaryControlError('synthetic primary')
    with pytest.raises(PrimaryControlError):execute_with_lifecycle(sliced,operation)
    assert bad.read_bytes()==raw and set(sliced.s.owned)==sliced.s.exits
    lifecycle=json.loads((tmp_path/'S1_PROCESS_LIFECYCLE.json').read_text());summary=json.loads((tmp_path/'FAILURE_SUMMARY.json').read_text())
    assert lifecycle['status']=='INCOMPLETE' and not lifecycle['success'] and lifecycle['events']
    assert lifecycle['malformed_records'][0]['sha256']==hashlib.sha256(raw).hexdigest()
    assert summary['primary']['type']=='PrimaryControlError' and summary['secondary']


def test_actual_child_exit_and_failed_failure_journal_still_abort(tmp_path,monkeypatch):
    sliced=owned_slice(tmp_path);launch_control(sliced);launch_control(sliced,'sim','failure')
    native_rename=adapter.os.rename
    def failed(source,destination,*a,**kw):
        if Path(destination).parent==sliced.s.output:raise PermissionError('Injected failure journal')
        return native_rename(source,destination,*a,**kw)
    monkeypatch.setattr(adapter.os,'rename',failed)
    start=time.monotonic()
    with pytest.raises(Denied):execute_with_lifecycle(sliced,lambda:wait(lambda:False,'synthetic receipt',5,check=sliced.s.check_required))
    assert time.monotonic()-start<2 and set(sliced.s.owned)==sliced.s.exits
    primary=json.loads((tmp_path/'PRIMARY_FAILURE.json').read_text());assert primary['captured_before_teardown'] and primary['primary']['frames']
    assert sliced.s.failure['kind']=='sim' and sliced.s.failure['exit_code']==23
    assert any(v['event']=='failure_wait' for v in sliced.s.abort_records)


def test_concurrent_real_sink_sequence_and_no_clobber(tmp_path):
    sliced=owned_slice(tmp_path)
    def operation():
        with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda i:sliced.s.record(dict(event='concurrent',identity=i)),range(60)))
    execute_with_lifecycle(sliced,operation)
    files=sorted((tmp_path/'processes').glob('event_*.json'));records=[json.loads(p.read_text()) for p in files]
    assert len(files)==61 and [p.name for p in files]==['event_%04d.json'%i for i in range(1,62)]
    assert {v['identity'] for v in records if v['event']=='concurrent'}==set(range(60))
    before=files[0].read_bytes()
    with pytest.raises(Denied,match='EVIDENCE_COLLISION'):adapter.atomic_json(files[0],dict(should_not_overwrite=True))
    assert files[0].read_bytes()==before


def test_secondary_stream_close_failure_still_waits_every_owned_child(tmp_path):
    sliced=owned_slice(tmp_path);first=launch_control(sliced);second=launch_control(sliced,'api1','idle')
    original=sliced.s.logs[first.pid][0]
    class FailedClose:
        def close(self):original.close();raise OSError('Synthetic secondary close')
    sliced.s.logs[first.pid]=(FailedClose(),sliced.s.logs[first.pid][1])
    def primary():raise RuntimeError('Synthetic primary')
    with pytest.raises(RuntimeError,match='Synthetic primary'):execute_with_lifecycle(sliced,primary)
    assert first.poll() is not None and second.poll() is not None
    assert set(sliced.s.owned)==sliced.s.exits
    assert any(x['phase']=='stream_close' for x in sliced.s.abort_errors)
    assert json.loads((tmp_path/'PRIMARY_FAILURE.json').read_text())['primary']['type']=='RuntimeError'


@pytest.mark.parametrize('fault',['shortwrite','size'])
def test_actual_sink_shortwrite_and_size_failures_block_http(tmp_path,monkeypatch,fault):
    sliced=owned_slice(tmp_path);launch_control(sliced)
    native_open=Path.open;native_stat=Path.stat
    class ShortStream:
        def __init__(self,stream):self.stream=stream
        def __enter__(self):self.stream.__enter__();return self
        def __exit__(self,*a):return self.stream.__exit__(*a)
        def write(self,data):return self.stream.write(data[:-1])
        def __getattr__(self,name):return getattr(self.stream,name)
    def opened(path,*a,**kw):
        stream=native_open(path,*a,**kw)
        return ShortStream(stream) if path.parent==sliced.s.output and path.suffix=='.tmp' and fault=='shortwrite' else stream
    def stat(path,*a,**kw):
        actual=native_stat(path,*a,**kw)
        return type('WrongSize',(),{'st_size':actual.st_size+1})() if path.parent==sliced.s.output and path.suffix=='.tmp' and fault=='size' else actual
    monkeypatch.setattr(Path,'open',opened);monkeypatch.setattr(Path,'stat',stat)
    with pytest.raises(Denied,match='SHORT_JOURNAL_WRITE' if fault=='shortwrite' else 'JOURNAL_FILE_SIZE'):
        execute_with_lifecycle(sliced,lambda:sliced.request('GET','/health'))
    assert request_count(sliced)==0 and set(sliced.s.owned)==sliced.s.exits
    assert list((tmp_path/'processes').glob('*.tmp'))
