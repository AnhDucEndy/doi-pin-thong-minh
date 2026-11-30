"""Safe failure evidence independent of the possibly broken event journal."""
from pathlib import Path
import sys,traceback,json,hashlib,math
from uuid import uuid4

from .adapter import atomic_json,Denied,strict_json_bytes


def exception_info(error):
    return dict(type=type(error).__name__,code=str(error) if isinstance(error,Denied) else 'REDACTED_LIBRARY_ERROR',
        frames=[dict(file=f.filename,line=f.lineno,function=f.name) for f in traceback.extract_tb(error.__traceback__)],
        temporary=getattr(error,'journal_temporary',None),destination=getattr(error,'journal_destination',None))


def failure_report(output,name,value):
    """Publication failure is secondary; never replace the operation exception."""
    path=Path(output)/(name+'.json')
    if path.exists():path=path.with_name(path.stem+'-'+uuid4().hex+'.json')
    try:atomic_json(path,value);return dict(published=True,path=str(path))
    except Exception as error:
        result=dict(published=False,path=str(path),error=exception_info(error))
        try:print(json.dumps(dict(event='SAFE_FAILURE_REPORT_UNAVAILABLE',report=name,error_type=type(error).__name__)),file=sys.stderr,flush=True)
        except Exception:pass
        return result


def read_journal(directory,run_id=None,supervisor_pid=None):
    records=[];errors=[]
    for path in sorted(Path(directory).glob('event_*.json')):
        raw=path.read_bytes()
        try:
            value=json.loads(raw)
            strict_json_bytes(value)
            if (not isinstance(value,dict) or not {'run_id','supervisor_pid','monotonic','event'}<=set(value)
                or type(value['run_id']) is not str or type(value['supervisor_pid']) is not int or value['supervisor_pid']<=0
                or type(value['event']) is not str or not value['event'] or type(value['monotonic']) not in (int,float)
                or not math.isfinite(value['monotonic']) or (run_id is not None and value['run_id']!=run_id)
                or (supervisor_pid is not None and value['supervisor_pid']!=supervisor_pid)):raise ValueError('JOURNAL_RECORD_SCHEMA')
            records.append(value)
        except (ValueError,UnicodeError) as error:
            errors.append(dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest(),size=len(raw),
                type=type(error).__name__,position=getattr(error,'pos',None),evidence_preserved=True))
    return records,errors


def execute_with_lifecycle(sliced,operation):
    primary=None;tb=None;secondary=[];result=None;primary_record=None
    try:result=operation()
    except BaseException as error:
        primary=error;tb=error.__traceback__;sliced.dispatch_stopped=True
        primary_record=exception_info(error)
        report=failure_report(sliced.output,'PRIMARY_FAILURE',dict(primary=primary_record,captured_before_teardown=True))
        if not report['published']:secondary.append(dict(phase='primary_failure_publication',error=report['error']))
    try:sliced.close(primary is None)
    except BaseException as error:secondary.append(exception_info(error))
    if primary is not None or secondary:
        failure_report(sliced.output,'FAILURE_SUMMARY',dict(primary=primary_record,secondary=secondary,
            teardown_errors=getattr(sliced,'teardown_errors',[]),primary_preserved=primary is not None))
    if primary is not None:raise primary.with_traceback(tb)
    if secondary:raise Denied('S1_TEARDOWN_FAILED')
    return result
