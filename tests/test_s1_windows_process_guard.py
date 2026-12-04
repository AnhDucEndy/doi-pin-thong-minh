"""Real Windows venv redirector + CIM/native-handle topology, no database."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from tools.g6_business.adapter import Denied
from tools.g6_business import s1_process_guard as guard, s1_recovery

ROOT=Path(__file__).resolve().parents[1]
DRIVER='''
import json,os,sys,time
from pathlib import Path
from tools.g6_business.s1_process_guard import inventory
root=Path(os.environ['CONTROL_WORKSPACE'])
output=Path(sys.argv[-1])
result=inventory(root,sys.orig_argv)
result['argv_shape']=sys.orig_argv[1:6]
result['actual_venv_launcher']=result['excluded_launcher_pid']==os.getppid()
with (output/('result-'+str(os.getpid())+'.json')).open('x',encoding='utf8') as f:json.dump(result,f)
if os.environ.get('CONTROL_HOLD'):
    deadline=time.monotonic()+25
    while not (output/'release').exists():
        if time.monotonic()>deadline:raise RuntimeError('CONTROL_RELEASE_TIMEOUT')
        time.sleep(.02)
'''


def driver(tmp_path):
    (tmp_path/'s1_recovery_windows_control.py').write_text(DRIVER,encoding='utf8')
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP')}
    env.update(PYTHONPATH=str(tmp_path)+os.pathsep+str(ROOT),PYTHONIOENCODING='utf8',
        PYTHON_DOTENV_DISABLED='1',CONTROL_WORKSPACE=str(ROOT))
    return [str(ROOT/'.venv/Scripts/python.exe'),'-B','-m','s1_recovery_windows_control',
        'admit','--output',str(tmp_path)],env


def test_actual_windows_launcher_is_verified_and_only_it_excluded(tmp_path):
    command,env=driver(tmp_path)
    p=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,timeout=25)
    (tmp_path/'stderr').write_bytes(p.stderr)
    assert p.returncode==0,p.stderr.decode(errors='replace')
    result=json.loads(next(tmp_path.glob('result-*.json')).read_text())
    assert result['ownership_verified'] and result['actual_venv_launcher']
    assert result['current_pid']!=result['excluded_launcher_pid']
    assert result['launcher_created']<=result['current_created']
    assert result['excluded_launcher_pid'] not in {r['ProcessId'] for r in result['survivors']}
    assert result['argv_shape']==['-B','-m','s1_recovery_windows_control','admit','--output']


def test_actual_unrelated_recovery_process_is_still_surviving(tmp_path):
    other=tmp_path/'other';other.mkdir();command,env=driver(other)
    held=subprocess.Popen(command,cwd=ROOT,env={**env,'CONTROL_HOLD':'1'},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+20
        while not list(other.glob('result-*.json')):
            assert held.poll() is None
            assert time.monotonic()<deadline
            time.sleep(.02)
        other_result=json.loads(next(other.glob('result-*.json')).read_text())
        own=tmp_path/'own';own.mkdir();command,env=driver(own)
        p=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,timeout=25)
        assert p.returncode==0,p.stderr.decode(errors='replace')
        result=json.loads(next(own.glob('result-*.json')).read_text())
        survivors={r['ProcessId'] for r in result['survivors']}
        assert held.pid in survivors and other_result['current_pid'] in survivors
        assert result['excluded_launcher_pid'] not in survivors
    finally:
        (other/'release').touch(exist_ok=False)
        stdout,stderr=held.communicate(timeout=15)
        (other/'held.stderr').write_bytes(stderr)
    assert held.returncode==0


def facts(tmp_path):
    argv=[str(ROOT/'.venv/Scripts/python.exe'),'-B','-m','tools.g6_business.s1_recovery',
        'admit','--output',str(tmp_path)]
    rows=[dict(ProcessId=2,ParentProcessId=1,Name='python.exe',ExecutablePath=sys._base_executable,
        CommandLine=subprocess.list2cmdline(argv),CreatedFileTime='200'),
        dict(ProcessId=1,ParentProcessId=99,Name='python.exe',ExecutablePath=argv[0],
        CommandLine=subprocess.list2cmdline(argv),CreatedFileTime='100')]
    native={2:dict(image=sys._base_executable,created=200,running=True),
        1:dict(image=argv[0],created=100,running=True)}
    return argv,rows,native


@pytest.mark.parametrize('wrong',['executable','argv','output','parent','creation','lifetime','sibling','unknown'])
def test_wrong_or_ambiguous_ownership_refused(tmp_path,wrong):
    argv,rows,native=facts(tmp_path)
    if wrong=='executable':rows[1]['ExecutablePath']=sys._base_executable
    elif wrong=='argv':rows[1]['CommandLine']=subprocess.list2cmdline([*argv[:4],'execute',*argv[5:]])
    elif wrong=='output':rows[1]['CommandLine']=subprocess.list2cmdline([*argv[:-1],str(tmp_path/'other')])
    elif wrong=='parent':rows[0]['ParentProcessId']=99
    elif wrong=='creation':rows[1]['CreatedFileTime']='110'
    elif wrong=='lifetime':native[1]['running']=False
    elif wrong=='sibling':rows.append(dict(ProcessId=3,ParentProcessId=1,Name='python.exe',ExecutablePath=argv[0],CommandLine='s1_recovery other',CreatedFileTime='200'))
    elif wrong=='unknown':rows[1]['CommandLine']=None
    with pytest.raises((Denied,TypeError)):guard.classify(rows,2,1,native,argv,ROOT)


@pytest.mark.parametrize('wrong',['module','stage','output'])
def test_recovery_wrapper_requires_exact_intended_command(monkeypatch,tmp_path,wrong):
    argv=[str(ROOT/'.venv/Scripts/python.exe'),'-B','-m','tools.g6_business.s1_recovery',
        'admit','--output',str(ROOT/s1_recovery.ATTEMPT)]
    if wrong=='module':argv[3]='other'
    elif wrong=='stage':argv[4]='prepare'
    else:argv[6]=str(tmp_path)
    monkeypatch.setattr(sys,'orig_argv',argv)
    with pytest.raises(Denied,match='RECOVERY_INTENDED_COMMAND'):s1_recovery.process_inventory()
