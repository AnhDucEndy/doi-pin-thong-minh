"""Standalone native Windows/psycopg read-only probe controls, no setup replay."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'services/backend')]
import argparse
import json
import os
import copy
from dataclasses import asdict

from tools.g6_business.adapter import Config, Denied
from tools.g6_business.s1_foreign_probe import prove
from tools.g6_business.native import install


def main():
    p=argparse.ArgumentParser();p.add_argument('--packet',required=True);p.add_argument('--output',required=True)
    p.add_argument('--mode',choices=('positive','missing','wrong','oid','parameter'),required=True);a=p.parse_args()
    packet=json.loads(Path(a.packet).read_text());output=Path(a.output).resolve()
    assert output.is_relative_to(ROOT/'.local') and not output.exists();output.mkdir()
    d=packet['config'];c=Config(**{**d,'ports':tuple(d['ports']),'routes':tuple(tuple(v) for v in d['routes'])}).validate()
    fixture=Path(packet['fixture']).resolve();assert fixture.is_relative_to(ROOT/'.local/s1-laptop')
    assert json.loads((fixture/'public.json').read_text())['config']==json.loads(json.dumps(asdict(c)))
    private=json.loads((fixture/'private_s1.json').read_text());names=copy.deepcopy(packet['names']);expected=copy.deepcopy(packet['targets'])
    if a.mode=='missing':names[0]['schema']='phase5_test_000000000000';expected[0]['schema']=names[0]['schema']
    if a.mode=='wrong':names[0]['schema']='phase5_test_111111111111'
    if a.mode=='oid':expected[0]['relation_oid']+=1
    if a.mode=='parameter':names[0]['table']='users; DROP TABLE users'
    events=[]
    def record(v):events.append(v)
    install(c,private['runtime_password'],output,record)
    import psycopg
    def connect():return psycopg.connect(host='127.0.0.1',port=c.target[0],dbname=c.database,user=c.role,password=private['runtime_password'])
    error=None
    try:prove(c,connect,names,expected,record)
    except Denied as e:error=str(e)
    wanted={'positive':None,'missing':'FOREIGN_TARGET_MISSING','wrong':'FOREIGN_TARGET_BINDING','oid':'FOREIGN_CATALOG_CHANGED','parameter':'FOREIGN_TARGET_SCOPE'}[a.mode]
    assert error==wanted,(error,wanted)
    denied=[v for v in events if v['event']=='historical_read_denied']
    assert len(denied)==(len(names) if a.mode=='positive' else 0)
    assert all(v['sqlstate']=='42501' for v in denied)
    result=dict(passed=True,mode=a.mode,pid=os.getpid(),parent_pid=os.getppid(),executable=sys.executable,
                error=error,events=events,read_only=True,setup_replayed=False)
    (output/'RESULT.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='events'}))


if __name__=='__main__':main()
